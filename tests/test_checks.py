from datetime import datetime, timedelta, timezone

import boto3
from botocore.stub import Stubber

from cost_watchdog import checks, pricing
from conftest import make_db, make_lb
from cost_watchdog.aws import make_client, make_clients


def client():
    return make_client("us-east-1")


def _instance(ec2, ami):
    return ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]


def ids(findings):
    return {f.resource_id for f in findings}


def test_stopped_instance_flagged_with_volume_cost(ec2, ami):
    running = _instance(ec2, ami)
    stopped = _instance(ec2, ami)
    ec2.stop_instances(InstanceIds=[stopped])

    findings = checks.stopped_instances(client())

    assert ids(findings) == {stopped}
    vol_id = ec2.describe_instances(InstanceIds=[stopped])["Reservations"][0]["Instances"][0]["BlockDeviceMappings"][0]["Ebs"]["VolumeId"]
    vol = ec2.describe_volumes(VolumeIds=[vol_id])["Volumes"][0]
    assert findings[0].monthly_cost == pricing.volume_monthly(vol["Size"], vol["VolumeType"])
    assert running not in ids(findings)


def test_only_unattached_volume_flagged(ec2, ami):
    inst = _instance(ec2, ami)
    attached = ec2.create_volume(AvailabilityZone="us-east-1a", Size=50, VolumeType="gp2")["VolumeId"]
    ec2.attach_volume(VolumeId=attached, InstanceId=inst, Device="/dev/sdf")
    loose = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp3")["VolumeId"]

    findings = checks.unattached_volumes(client())

    assert ids(findings) == {loose}
    assert findings[0].monthly_cost == 8.00
    assert "Snapshots also cost money" in findings[0].fix


def test_old_snapshot_flagged_young_and_ami_snapshots_skipped(ec2):
    vol = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100)["VolumeId"]
    plain = ec2.create_snapshot(VolumeId=vol)["SnapshotId"]
    # moto ignores passed mappings and creates its own snapshot for the AMI, so read it back.
    image_id = ec2.register_image(Name="kept-ami", RootDeviceName="/dev/xvda")["ImageId"]
    image = ec2.describe_images(ImageIds=[image_id])["Images"][0]
    backs_ami = image["BlockDeviceMappings"][0]["Ebs"]["SnapshotId"]
    now = datetime.now(timezone.utc)

    old = ids(checks.old_snapshots(client(), now=now + timedelta(days=100)))
    young = ids(checks.old_snapshots(client(), now=now + timedelta(days=10)))

    assert plain in old
    assert backs_ami not in old
    assert plain not in young


def test_unused_eips(ec2, ami):
    running = _instance(ec2, ami)
    stopped = _instance(ec2, ami)
    free = ec2.allocate_address(Domain="vpc")["AllocationId"]
    on_running = ec2.allocate_address(Domain="vpc")["AllocationId"]
    on_stopped = ec2.allocate_address(Domain="vpc")["AllocationId"]
    ec2.associate_address(AllocationId=on_running, InstanceId=running)
    ec2.associate_address(AllocationId=on_stopped, InstanceId=stopped)
    ec2.stop_instances(InstanceIds=[stopped])

    findings = checks.unused_eips(client())

    assert ids(findings) == {free, on_stopped}
    kinds = {f.resource_id: f.kind for f in findings}
    assert kinds == {free: "Unused Elastic IP", on_stopped: "Elastic IP on stopped instance"}
    assert all(f.monthly_cost == 3.60 for f in findings)


def test_run_all_sorted_by_cost_descending(ec2):
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=10)
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=500)
    ec2.allocate_address(Domain="vpc")

    findings, skipped = checks.run_all(make_clients("us-east-1"))
    costs = [f.monthly_cost for f in findings]
    assert skipped == []

    assert costs == sorted(costs, reverse=True)
    assert len(costs) == 3


def test_unattached_volumes_follows_pagination():
    c = client()
    vol = {"VolumeId": "", "Size": 10, "VolumeType": "gp2"}
    with Stubber(c) as stub:
        stub.add_response("describe_volumes", {"Volumes": [dict(vol, VolumeId="vol-1")], "NextToken": "t"})
        stub.add_response("describe_volumes", {"Volumes": [dict(vol, VolumeId="vol-2")]})
        findings = checks.unattached_volumes(c)
    assert ids(findings) == {"vol-1", "vol-2"}


def test_gp2_to_gp3(ec2, ami):
    inst = _instance(ec2, ami)  # its 8 GB gp2 root volume is in-use too
    small = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")["VolumeId"]
    big = ec2.create_volume(AvailabilityZone="us-east-1a", Size=1000, VolumeType="gp2")["VolumeId"]
    already = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp3")["VolumeId"]
    loose = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")["VolumeId"]
    for vol, dev in ((small, "/dev/sdf"), (big, "/dev/sdg"), (already, "/dev/sdh")):
        ec2.attach_volume(VolumeId=vol, InstanceId=inst, Device=dev)

    costs = {f.resource_id: f.monthly_cost for f in checks.gp2_to_gp3(client())}

    assert costs[small] == 2.00
    assert costs[big] == 15.00  # 1000 x 0.02 = 20, minus 5 for gp3 throughput to match gp2
    assert already not in costs and loose not in costs


def test_gp2_on_stopped_instance_not_flagged(ec2, ami):
    inst = _instance(ec2, ami)
    ec2.stop_instances(InstanceIds=[inst])
    assert checks.gp2_to_gp3(client()) == []


def test_idle_load_balancers(ec2, ami, subnets):
    up = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, SubnetId=subnets[0])["Instances"][0]["InstanceId"]
    down = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, SubnetId=subnets[0])["Instances"][0]["InstanceId"]
    make_lb(ec2, subnets, "healthy-lb", target_instance=up)
    make_lb(ec2, subnets, "dead-lb", target_instance=down)
    make_lb(ec2, subnets, "empty-lb")
    ec2.stop_instances(InstanceIds=[down])

    findings = checks.idle_load_balancers(make_clients("us-east-1")["elbv2"])

    assert ids(findings) == {"dead-lb", "empty-lb"}
    assert all(f.monthly_cost == 16.20 for f in findings)


def _nat(ec2, subnet):
    eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
    return ec2.create_nat_gateway(SubnetId=subnet, AllocationId=eip)["NatGateway"]["NatGatewayId"]


def test_idle_nat_gateways(ec2, subnets):
    busy, quiet = _nat(ec2, subnets[0]), _nat(ec2, subnets[1])
    clients = make_clients("us-east-1")
    boto3.client("cloudwatch", region_name="us-east-1").put_metric_data(
        Namespace="AWS/NATGateway",
        MetricData=[{"MetricName": "BytesOutToDestination", "Dimensions": [{"Name": "NatGatewayId", "Value": busy}], "Value": 5e9}],
    )

    findings = checks.idle_nat_gateways(clients["ec2"], clients["cloudwatch"], now=datetime.now(timezone.utc) + timedelta(days=1))

    assert ids(findings) == {quiet}
    assert findings[0].monthly_cost == 32.40
    # NAT Elastic IPs are in use by the NAT, not reported as unused.
    assert checks.unused_eips(clients["ec2"]) == []


def test_idle_rds():
    make_db("busy-db")
    make_db("idle-db")
    clients = make_clients("us-east-1")
    now = datetime.now(timezone.utc) + timedelta(days=8)
    boto3.client("cloudwatch", region_name="us-east-1").put_metric_data(
        Namespace="AWS/RDS",
        MetricData=[{
            "MetricName": "DatabaseConnections",
            "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": "busy-db"}],
            "Value": 5,
            "Timestamp": now - timedelta(days=3),
        }],
    )

    findings = checks.idle_rds(clients["rds"], clients["cloudwatch"], now=now)

    assert ids(findings) == {"idle-db"}
    assert findings[0].monthly_cost == 12.24 + 2.30  # db.t3.micro 0.017 x 720 + 20 GB x 0.115
    # Created today: not enough history, so not flagged.
    assert checks.idle_rds(clients["rds"], clients["cloudwatch"]) == []


def test_idle_rds_unknown_class_prices_storage_only():
    make_db("odd-db", instance_class="db.x2iedn.24xlarge")
    clients = make_clients("us-east-1")
    now = datetime.now(timezone.utc) + timedelta(days=8)

    [finding] = checks.idle_rds(clients["rds"], clients["cloudwatch"], now=now)

    assert finding.monthly_cost == 2.30
    assert "not priced" in finding.detail


def test_logs_without_retention():
    logs = boto3.client("logs", region_name="us-east-1")
    logs.create_log_group(logGroupName="/app/kept")
    logs.put_retention_policy(logGroupName="/app/kept", retentionInDays=30)
    logs.create_log_group(logGroupName="/app/forever")

    findings = checks.logs_without_retention(make_clients("us-east-1")["logs"])

    assert ids(findings) == {"/app/forever"}
    assert "Set a retention period" in findings[0].fix


def test_full_scan_finds_every_kind(full_account):
    findings, skipped = checks.run_all(make_clients("us-east-1"), now=datetime.now(timezone.utc) + timedelta(days=100))
    assert skipped == []
    assert {f.kind for f in findings} >= {
        "Stopped EC2 instance", "Unattached EBS volume", "Old EBS snapshot", "Unused Elastic IP",
        "gp2 volume could be gp3", "Load balancer with no healthy targets", "Idle NAT gateway",
        "Idle RDS database", "Log group with no retention",
    }
