"""Waste checks. Each check takes an EC2 client and returns a list of Findings."""
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from botocore.exceptions import ClientError, EndpointConnectionError

from . import pricing
from .aws import ACCESS_DENIED_CODES, REGION_DOWN_CODES, THROTTLE_CODES, ReadOnlyViolation, make_clients

SNAPSHOT_MAX_AGE = timedelta(days=90)
LOOKBACK = timedelta(days=7)  # metric window for NAT and RDS checks
NAT_IDLE_BYTES = 1e9  # under 1 GB in the window counts as idle


@dataclass(frozen=True)
class Finding:
    kind: str
    resource_id: str
    region: str
    monthly_cost: float
    detail: str
    fix: str


@dataclass(frozen=True)
class Skipped:
    region: str
    check: str
    reason: str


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


def gp2_to_gp3(client):
    region = client.meta.region_name
    stopped = {i["InstanceId"] for i in _instances(client, "stopped")}
    filters = [{"Name": "volume-type", "Values": ["gp2"]}, {"Name": "status", "Values": ["in-use"]}]
    findings = []
    for v in _pages(client, "describe_volumes", "Volumes", Filters=filters):
        # Volumes on stopped instances are covered by stopped_instances (delete, not migrate).
        if any(a.get("InstanceId") in stopped for a in v.get("Attachments", [])):
            continue
        saving = pricing.gp3_savings(v["Size"])
        if saving <= 0:
            continue
        findings.append(Finding(
            kind="gp2 volume could be gp3",
            resource_id=v["VolumeId"],
            region=region,
            monthly_cost=saving,
            detail=f"{v['Size']} GB gp2 volume. Saving already pays for gp3 IOPS/throughput to match gp2.",
            fix="Change the volume type to gp3 (no downtime).",
        ))
    return findings


def idle_load_balancers(elbv2):
    region = elbv2.meta.region_name
    findings = []
    for lb in _pages(elbv2, "describe_load_balancers", "LoadBalancers"):
        if lb.get("Type") not in ("application", "network"):
            continue
        try:
            groups = list(_pages(elbv2, "describe_target_groups", "TargetGroups", LoadBalancerArn=lb["LoadBalancerArn"]))
        except elbv2.exceptions.TargetGroupNotFoundException:  # some backends raise instead of returning []
            groups = []
        healthy = any(
            t["TargetHealth"]["State"] == "healthy"
            for g in groups
            for t in elbv2.describe_target_health(TargetGroupArn=g["TargetGroupArn"])["TargetHealthDescriptions"]
        )
        if healthy:
            continue
        why = f"none of its {len(groups)} target group(s) has a healthy target" if groups else "it has no target groups"
        findings.append(Finding(
            kind="Load balancer with no healthy targets",
            resource_id=lb["LoadBalancerName"],
            region=region,
            monthly_cost=pricing.lb_monthly(),
            detail=f"{lb['Type'].title()} load balancer: {why}. Cost is base hours only (no LCU).",
            fix="Delete the load balancer, or fix or attach its targets.",
        ))
    return findings


def _metric_total(cloudwatch, namespace, metric, dimension, value, now, statistic):
    points = cloudwatch.get_metric_statistics(
        Namespace=namespace,
        MetricName=metric,
        Dimensions=[{"Name": dimension, "Value": value}],
        StartTime=now - LOOKBACK,
        EndTime=now,
        Period=86400,
        Statistics=[statistic],
    )["Datapoints"]
    values = [p[statistic] for p in points]
    return (sum(values) if statistic == "Sum" else max(values)) if values else 0


def idle_nat_gateways(ec2, cloudwatch, now=None):
    region = ec2.meta.region_name
    now = now or datetime.now(timezone.utc)
    filters = [{"Name": "state", "Values": ["available"]}]
    findings = []
    for nat in _pages(ec2, "describe_nat_gateways", "NatGateways", Filter=filters):
        nat_id = nat["NatGatewayId"]
        total = sum(
            _metric_total(cloudwatch, "AWS/NATGateway", m, "NatGatewayId", nat_id, now, "Sum")
            for m in ("BytesOutToDestination", "BytesInFromDestination")
        )
        if total >= NAT_IDLE_BYTES:
            continue
        findings.append(Finding(
            kind="Idle NAT gateway",
            resource_id=nat_id,
            region=region,
            monthly_cost=pricing.nat_monthly(),
            detail=f"Only {total / 1e6:,.1f} MB of traffic in the last {LOOKBACK.days} days.",
            fix="Delete the NAT gateway if no private subnet needs internet access.",
        ))
    return findings


def idle_rds(rds, cloudwatch, now=None):
    region = rds.meta.region_name
    now = now or datetime.now(timezone.utc)
    findings = []
    for db in _pages(rds, "describe_db_instances", "DBInstances"):
        # A database younger than the window has no full metric history yet.
        if db["DBInstanceStatus"] != "available" or db["InstanceCreateTime"] > now - LOOKBACK:
            continue
        db_id = db["DBInstanceIdentifier"]
        if _metric_total(cloudwatch, "AWS/RDS", "DatabaseConnections", "DBInstanceIdentifier", db_id, now, "Maximum") > 0:
            continue
        instance = pricing.rds_instance_monthly(db["DBInstanceClass"], db.get("MultiAZ", False))
        storage = pricing.rds_storage_monthly(db["AllocatedStorage"])
        priced = "" if instance is not None else " Instance hours not priced for this class: storage only."
        findings.append(Finding(
            kind="Idle RDS database",
            resource_id=db_id,
            region=region,
            monthly_cost=round((instance or 0) + storage, 2),
            detail=f"{db['DBInstanceClass']} {db['Engine']}: zero connections in the last {LOOKBACK.days} days.{priced}",
            fix="Take a final snapshot, then stop or delete the database.",
        ))
    return findings


def logs_without_retention(logs):
    region = logs.meta.region_name
    return [
        Finding(
            kind="Log group with no retention",
            resource_id=g["logGroupName"],
            region=region,
            monthly_cost=pricing.logs_monthly(g.get("storedBytes", 0)),
            detail=f"Keeps logs forever ({g.get('storedBytes', 0) / 1e6:,.1f} MB stored). Cost is an upper bound: all current storage.",
            fix="Set a retention period (for example 30 days).",
        )
        for g in _pages(logs, "describe_log_groups", "logGroups")
        if "retentionInDays" not in g
    ]


CHECKS = [
    ("Stopped EC2 instances", lambda c, now: stopped_instances(c["ec2"])),
    ("Unattached EBS volumes", lambda c, now: unattached_volumes(c["ec2"])),
    ("Old EBS snapshots", lambda c, now: old_snapshots(c["ec2"], now)),
    ("Unused Elastic IPs", lambda c, now: unused_eips(c["ec2"])),
    ("gp2 to gp3", lambda c, now: gp2_to_gp3(c["ec2"])),
    ("Idle load balancers", lambda c, now: idle_load_balancers(c["elbv2"])),
    ("Idle NAT gateways", lambda c, now: idle_nat_gateways(c["ec2"], c["cloudwatch"], now)),
    ("Idle RDS databases", lambda c, now: idle_rds(c["rds"], c["cloudwatch"], now)),
    ("Log group retention", lambda c, now: logs_without_retention(c["logs"])),
]


class _RegionDown(Exception):
    pass


def _skip_reason(exc):
    """Reason text for a failed check. Raises _RegionDown when the whole region is unusable."""
    if isinstance(exc, EndpointConnectionError):
        raise _RegionDown("Region unreachable.")
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {})
        code, message = error.get("Code", ""), error.get("Message", "")
        if code in REGION_DOWN_CODES:
            raise _RegionDown(f"Region not enabled or credentials not valid there ({code}).")
        if code in ACCESS_DENIED_CODES:
            return f"Missing permission: {message or code}"
        if code in THROTTLE_CODES:
            return "AWS throttled the request; re-run later."
        return f"AWS error {code}: {message}"
    print(f"warning: unexpected error: {exc!r}", file=sys.stderr)
    return f"Unexpected error ({type(exc).__name__})."


def run_all(clients, now=None):
    """Run every check independently. Returns (findings, skipped); one failure never stops the rest."""
    region = clients["ec2"].meta.region_name
    findings, skipped = [], []
    for name, check in CHECKS:
        try:
            findings += check(clients, now)
        except ReadOnlyViolation:
            raise  # a safety bug must stop the scan, never be skipped
        except Exception as exc:
            try:
                skipped.append(Skipped(region, name, _skip_reason(exc)))
            except _RegionDown as down:
                return [], [Skipped(region, "All checks", str(down))]
    return sorted(findings, key=lambda f: f.monthly_cost, reverse=True), skipped


def list_regions(ec2):
    """Regions enabled for this account."""
    enabled = {"opt-in-not-required", "opted-in"}
    return sorted(r["RegionName"] for r in ec2.describe_regions()["Regions"] if r.get("OptInStatus") in enabled)


def scan(regions, session=None, now=None):
    findings, skipped = [], []
    for region in regions:
        f, s = run_all(make_clients(region, session), now)
        findings += f
        skipped += s
    return sorted(findings, key=lambda f: f.monthly_cost, reverse=True), skipped
