from datetime import datetime, timedelta, timezone

from botocore.stub import Stubber

from cost_watchdog import checks, pricing
from cost_watchdog.aws import make_client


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

    costs = [f.monthly_cost for f in checks.run_all(client())]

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
