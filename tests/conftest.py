import boto3
import pytest
from moto import mock_aws

REGION = "us-east-1"


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch):
    # Fake creds + mock_aws on every test, so nothing can reach real AWS.
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SECURITY_TOKEN", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    for key in ("AWS_ENDPOINT_URL", "AWS_PROFILE", "AWS_ROLE_ARN", "AWS_WEB_IDENTITY_TOKEN_FILE"):
        monkeypatch.delenv(key, raising=False)  # tests must never follow a real endpoint or profile
    with mock_aws():
        yield


@pytest.fixture
def ec2():
    """Unguarded client, used only to seed fake resources."""
    return boto3.client("ec2", region_name=REGION)


@pytest.fixture
def ami(ec2):
    return ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]


@pytest.fixture
def subnets(ec2):
    return [s["SubnetId"] for s in ec2.describe_subnets()["Subnets"]][:2]


def make_db(name, instance_class="db.t3.micro"):
    boto3.client("rds", region_name=REGION).create_db_instance(
        DBInstanceIdentifier=name,
        DBInstanceClass=instance_class,
        Engine="mysql",
        AllocatedStorage=20,
        MasterUsername="admin",
        MasterUserPassword="not-a-real-password",
    )


def make_lb(ec2, subnets, name, target_instance=None):
    """ALB; with target_instance, adds a listener -> target group -> that instance."""
    elb = boto3.client("elbv2", region_name=REGION)
    lb = elb.create_load_balancer(Name=name, Subnets=subnets)["LoadBalancers"][0]["LoadBalancerArn"]
    if target_instance:
        vpc = ec2.describe_vpcs()["Vpcs"][0]["VpcId"]
        tg = elb.create_target_group(Name=f"{name}-tg", Protocol="HTTP", Port=80, VpcId=vpc)["TargetGroups"][0]["TargetGroupArn"]
        elb.create_listener(LoadBalancerArn=lb, Protocol="HTTP", Port=80, DefaultActions=[{"Type": "forward", "TargetGroupArn": tg}])
        elb.register_targets(TargetGroupArn=tg, Targets=[{"Id": target_instance}])
    return name


@pytest.fixture
def full_account(ec2, ami, subnets):
    """One resource for every check, so a full scan exercises every API call."""
    running = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, SubnetId=subnets[0])["Instances"][0]["InstanceId"]
    stopped = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, SubnetId=subnets[0])["Instances"][0]["InstanceId"]
    make_lb(ec2, subnets, "idle-lb", target_instance=stopped)  # register first: only running targets allowed
    ec2.stop_instances(InstanceIds=[stopped])
    vol = ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")["VolumeId"]
    ec2.create_snapshot(VolumeId=vol)
    ec2.allocate_address(Domain="vpc")
    nat_eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
    ec2.create_nat_gateway(SubnetId=subnets[0], AllocationId=nat_eip)
    make_db("idle-db")
    boto3.client("logs", region_name=REGION).create_log_group(logGroupName="/app/forever")
    return {"running": running, "stopped": stopped}
