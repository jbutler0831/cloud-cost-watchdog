"""Seed a local moto server with sample waste, for a no-AWS demo.

Run `moto_server -p 5000` first, then:
    AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=x python scripts/seed_demo.py
"""
import os

import boto3

assert os.environ.get("AWS_ENDPOINT_URL"), "Set AWS_ENDPOINT_URL so this never touches real AWS."
R = "us-east-1"

ec2 = boto3.client("ec2", region_name=R)
ami = ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]
vpc = ec2.describe_vpcs()["Vpcs"][0]["VpcId"]
subnets = [s["SubnetId"] for s in ec2.describe_subnets()["Subnets"]][:2]


def instance():
    return ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, SubnetId=subnets[0])["Instances"][0]["InstanceId"]


running, stopped = instance(), instance()

# Load balancer whose only target is about to be stopped.
elb = boto3.client("elbv2", region_name=R)
lb = elb.create_load_balancer(Name="old-web-lb", Subnets=subnets)["LoadBalancers"][0]["LoadBalancerArn"]
tg = elb.create_target_group(Name="old-web-tg", Protocol="HTTP", Port=80, VpcId=vpc)["TargetGroups"][0]["TargetGroupArn"]
elb.create_listener(LoadBalancerArn=lb, Protocol="HTTP", Port=80, DefaultActions=[{"Type": "forward", "TargetGroupArn": tg}])
elb.register_targets(TargetGroupArn=tg, Targets=[{"Id": stopped}])
ec2.stop_instances(InstanceIds=[stopped])

ec2.create_volume(AvailabilityZone="us-east-1a", Size=500, VolumeType="gp2")
ec2.create_volume(AvailabilityZone="us-east-1a", Size=200, VolumeType="gp3")
data = ec2.create_volume(AvailabilityZone="us-east-1a", Size=1000, VolumeType="gp2")["VolumeId"]
ec2.attach_volume(VolumeId=data, InstanceId=running, Device="/dev/sdf")
ec2.create_snapshot(VolumeId=data, Description="old backup")

ec2.allocate_address(Domain="vpc")
eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
ec2.associate_address(AllocationId=eip, InstanceId=stopped)
nat_eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
ec2.create_nat_gateway(SubnetId=subnets[0], AllocationId=nat_eip)

boto3.client("rds", region_name=R).create_db_instance(
    DBInstanceIdentifier="legacy-reports-db",
    DBInstanceClass="db.t3.medium",
    Engine="postgres",
    AllocatedStorage=100,
    MasterUsername="demo",
    MasterUserPassword="not-a-real-password",
)
logs = boto3.client("logs", region_name=R)
logs.create_log_group(logGroupName="/demo/api")
logs.create_log_group(logGroupName="/demo/worker")
logs.put_retention_policy(logGroupName="/demo/worker", retentionInDays=30)

print("Seeded demo waste: EC2, EBS, snapshot, Elastic IPs, NAT gateway, load balancer, RDS, log groups.")
