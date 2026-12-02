from botocore.stub import Stubber

from cost_watchdog import checks
from cost_watchdog.aws import make_client
from cost_watchdog.cli import main


def test_list_regions_keeps_only_enabled():
    ec2 = make_client("us-east-1")
    with Stubber(ec2) as stub:
        stub.add_response("describe_regions", {"Regions": [
            {"RegionName": "us-east-1", "OptInStatus": "opt-in-not-required"},
            {"RegionName": "af-south-1", "OptInStatus": "opted-in"},
            {"RegionName": "me-south-1", "OptInStatus": "not-opted-in"},
        ]})
        assert checks.list_regions(ec2) == ["af-south-1", "us-east-1"]


def test_all_regions_scans_each_region(monkeypatch, tmp_path, capsys):
    import boto3
    for region, size in (("us-east-1", 100), ("eu-west-1", 300)):
        boto3.client("ec2", region_name=region).create_volume(AvailabilityZone=f"{region}a", Size=size, VolumeType="gp2")
    monkeypatch.setattr("cost_watchdog.cli.list_regions", lambda ec2: ["eu-west-1", "us-east-1"])
    out = tmp_path / "r.html"

    assert main(["scan", "--all-regions", "--output", str(out)]) == 0

    html = out.read_text()
    assert "<th>Region</th>" in html
    assert "By region: eu-west-1 $30.00 &middot; us-east-1 $10.00" in html
    assert "in 2 region(s)" in capsys.readouterr().out


def test_all_regions_one_region_down(monkeypatch, tmp_path):
    from botocore.exceptions import ClientError
    real_run_all = checks.run_all

    def flaky(clients, now=None):
        if clients["ec2"].meta.region_name != "ap-east-1":
            return real_run_all(clients, now)

        def region_down(c, n):
            raise ClientError({"Error": {"Code": "AuthFailure", "Message": "x"}}, "DescribeInstances")

        saved = checks.CHECKS
        checks.CHECKS = [("Stopped EC2 instances", region_down)] + saved[1:]
        try:
            return real_run_all(clients, now)
        finally:
            checks.CHECKS = saved

    import boto3
    boto3.client("ec2", region_name="us-east-1").create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")
    monkeypatch.setattr("cost_watchdog.cli.list_regions", lambda ec2: ["ap-east-1", "us-east-1"])
    monkeypatch.setattr(checks, "run_all", flaky)
    out = tmp_path / "r.html"

    assert main(["scan", "--all-regions", "--output", str(out)]) == 0

    html = out.read_text()
    assert "Total may be incomplete: 1 check(s) skipped" in html
    assert "<td>ap-east-1</td><td>All checks</td>" in html
    assert "$10.00" in html  # us-east-1 still scanned
