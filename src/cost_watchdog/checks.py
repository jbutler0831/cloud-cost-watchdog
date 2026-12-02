"""Waste checks. Each check takes an EC2 client and returns a list of Findings."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import pricing

SNAPSHOT_MAX_AGE = timedelta(days=90)


@dataclass(frozen=True)
class Finding:
    kind: str
    resource_id: str
    region: str
    monthly_cost: float
    detail: str
    fix: str


def _pages(client, operation, key, **kwargs):
    for page in client.get_paginator(operation).paginate(**kwargs):
        yield from page[key]


def _instances(client, state):
    filters = [{"Name": "instance-state-name", "Values": [state]}]
    for reservation in _pages(client, "describe_instances", "Reservations", Filters=filters):
        yield from reservation["Instances"]


def stopped_instances(client):
    region = client.meta.region_name
    volumes = {v["VolumeId"]: v for v in _pages(client, "describe_volumes", "Volumes")}
    findings = []
    for inst in _instances(client, "stopped"):
        vol_ids = [m["Ebs"]["VolumeId"] for m in inst.get("BlockDeviceMappings", []) if "Ebs" in m]
        attached = [volumes[v] for v in vol_ids if v in volumes]
        if not attached:
            continue
        cost = round(sum(pricing.volume_monthly(v["Size"], v["VolumeType"]) for v in attached), 2)
        size = sum(v["Size"] for v in attached)
        findings.append(Finding(
            kind="Stopped EC2 instance",
            resource_id=inst["InstanceId"],
            region=region,
            monthly_cost=cost,
            detail=f"Stopped, but still pays for {len(attached)} EBS volume(s), {size} GB total.",
            fix="Snapshot the volumes if you need the data, then terminate the instance. Snapshots also cost money, so only keep the ones you need.",
        ))
    return findings


def unattached_volumes(client):
    region = client.meta.region_name
    filters = [{"Name": "status", "Values": ["available"]}]
    return [
        Finding(
            kind="Unattached EBS volume",
            resource_id=v["VolumeId"],
            region=region,
            monthly_cost=pricing.volume_monthly(v["Size"], v["VolumeType"]),
            detail=f"{v['Size']} GB {v['VolumeType']} volume not attached to any instance.",
            fix="Snapshot it if you need the data, then delete the volume. Snapshots also cost money, so only keep the ones you need.",
        )
        for v in _pages(client, "describe_volumes", "Volumes", Filters=filters)
    ]


def old_snapshots(client, now=None):
    region = client.meta.region_name
    now = now or datetime.now(timezone.utc)
    cutoff = now - SNAPSHOT_MAX_AGE
    # AWS refuses to delete snapshots that back a registered AMI, so skip them.
    ami_snapshots = {
        m["Ebs"]["SnapshotId"]
        for image in _pages(client, "describe_images", "Images", Owners=["self"])
        for m in image.get("BlockDeviceMappings", [])
        if "SnapshotId" in m.get("Ebs", {})
    }
    findings = []
    for s in _pages(client, "describe_snapshots", "Snapshots", OwnerIds=["self"]):
        if s["StartTime"] >= cutoff or s["SnapshotId"] in ami_snapshots:
            continue
        age = (now - s["StartTime"]).days
        findings.append(Finding(
            kind="Old EBS snapshot",
            resource_id=s["SnapshotId"],
            region=region,
            monthly_cost=pricing.snapshot_monthly(s["VolumeSize"]),
            detail=f"{age} days old, from a {s['VolumeSize']} GB volume. Cost is an upper bound: snapshots are incremental.",
            fix="Confirm no one needs it for restore, then delete the snapshot.",
        ))
    return findings


def unused_eips(client):
    region = client.meta.region_name
    stopped = {i["InstanceId"] for i in _instances(client, "stopped")}
    findings = []
    for a in client.describe_addresses()["Addresses"]:  # not paginated by AWS
        if "AssociationId" in a and a.get("InstanceId") not in stopped:
            continue
        on_stopped = "AssociationId" in a
        where = f"attached to stopped instance {a['InstanceId']}" if on_stopped else "not attached to anything"
        findings.append(Finding(
            kind="Elastic IP on stopped instance" if on_stopped else "Unused Elastic IP",
            resource_id=a.get("AllocationId", a["PublicIp"]),
            region=region,
            monthly_cost=pricing.eip_monthly(),
            detail=f"{a['PublicIp']} is {where}.",
            fix="Release the Elastic IP if nothing depends on that address.",
        ))
    return findings


def run_all(client, now=None):
    findings = (
        stopped_instances(client)
        + unattached_volumes(client)
        + old_snapshots(client, now)
        + unused_eips(client)
    )
    return sorted(findings, key=lambda f: f.monthly_cost, reverse=True)
