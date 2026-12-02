"""Seed a local moto server with sample waste, for a no-AWS demo.

Run `moto_server -p 5000` first, then:
    AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=x python scripts/seed_demo.py
"""
import os

import boto3

assert os.environ.get("AWS_ENDPOINT_URL"), "Set AWS_ENDPOINT_URL so this never touches real AWS."

ec2 = boto3.client("ec2", region_name="us-east-1")
ami = ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]
stopped = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]
ec2.stop_instances(InstanceIds=[stopped])
ec2.create_volume(AvailabilityZone="us-east-1a", Size=500, VolumeType="gp2")
ec2.create_volume(AvailabilityZone="us-east-1a", Size=200, VolumeType="gp3")
ec2.allocate_address(Domain="vpc")
eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
ec2.associate_address(AllocationId=eip, InstanceId=stopped)
print("Seeded: 1 stopped instance, 2 unattached volumes, 2 unused Elastic IPs.")
