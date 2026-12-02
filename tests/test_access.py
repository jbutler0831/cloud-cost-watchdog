from botocore.exceptions import ClientError

from cost_watchdog import access
from cost_watchdog.cli import main


def test_check_access_all_pass_under_moto(capsys):
    assert main(["check-access"]) == 0
    out = capsys.readouterr().out
    assert out.count("PASS") == len(access.ACCESS_CHECKS)
    assert "FAIL" not in out
    assert f"{len(access.ACCESS_CHECKS)}/{len(access.ACCESS_CHECKS)} permissions OK." in out


def test_check_access_reports_missing_permission(monkeypatch, capsys):
    def denied(client):
        raise ClientError({"Error": {"Code": "UnauthorizedOperation", "Message": "not allowed"}}, "DescribeVolumes")

    patched = [(a, k, denied if a == "ec2:DescribeVolumes" else call) for a, k, call in access.ACCESS_CHECKS]
    monkeypatch.setattr(access, "ACCESS_CHECKS", patched)

    assert main(["check-access"]) == 1

    out = capsys.readouterr().out
    row = next(line for line in out.splitlines() if line.startswith("ec2:DescribeVolumes"))
    assert "FAIL" in row and "UnauthorizedOperation" in row
    assert "1 missing." in out


def test_not_found_still_counts_as_permission_granted(monkeypatch):
    def not_found(client):
        raise ClientError({"Error": {"Code": "TargetGroupNotFound", "Message": "x"}}, "DescribeTargetHealth")

    monkeypatch.setattr(access, "ACCESS_CHECKS", [("elasticloadbalancing:DescribeTargetHealth", "elbv2", not_found)])
    from cost_watchdog.aws import make_clients
    [(action, ok, detail)] = access.check_access(make_clients("us-east-1"))
    assert ok and "TargetGroupNotFound" in detail
