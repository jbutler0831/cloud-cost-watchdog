"""Each check runs alone: errors become "Skipped" rows, never a crashed scan."""
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from cost_watchdog import checks
from cost_watchdog.aws import ReadOnlyViolation, make_clients


def client_error(code, message="nope", op="DescribeVolumes"):
    return ClientError({"Error": {"Code": code, "Message": message}}, op)


def fail_with(monkeypatch, check_index, exc):
    patched = list(checks.CHECKS)
    name, _ = patched[check_index]

    def boom(clients, now):
        raise exc

    patched[check_index] = (name, boom)
    monkeypatch.setattr(checks, "CHECKS", patched)
    return name


def seed_waste(ec2):
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")  # unattached: $10
    ec2.allocate_address(Domain="vpc")  # unused EIP: $3.60


def test_access_denied_skips_one_check_and_keeps_the_rest(monkeypatch, ec2):
    seed_waste(ec2)
    name = fail_with(monkeypatch, 1, client_error("UnauthorizedOperation", "not allowed: ec2:DescribeVolumes"))

    findings, skipped = checks.run_all(make_clients("us-east-1"))

    assert [(s.check, s.region) for s in skipped] == [(name, "us-east-1")]
    assert skipped[0].reason.startswith("Missing permission")
    assert "Unused Elastic IP" in {f.kind for f in findings}  # other checks still ran
    assert "Unattached EBS volume" not in {f.kind for f in findings}


@pytest.mark.parametrize("code", ["AccessDenied", "AccessDeniedException", "AuthorizationError"])
def test_all_access_denied_codes(monkeypatch, code):
    fail_with(monkeypatch, 5, client_error(code))
    _, skipped = checks.run_all(make_clients("us-east-1"))
    assert skipped[0].reason.startswith("Missing permission")


def test_throttling_is_skipped(monkeypatch):
    fail_with(monkeypatch, 0, client_error("ThrottlingException"))
    _, skipped = checks.run_all(make_clients("us-east-1"))
    assert "throttled" in skipped[0].reason


def test_unexpected_error_is_skipped_not_crashed(monkeypatch, capsys):
    fail_with(monkeypatch, 2, KeyError("StartTime"))
    _, skipped = checks.run_all(make_clients("us-east-1"))
    assert skipped[0].reason == "Unexpected error (KeyError)."
    assert "KeyError" in capsys.readouterr().err


@pytest.mark.parametrize("exc", [client_error("AuthFailure"), client_error("OptInRequired"),
                                 EndpointConnectionError(endpoint_url="https://ec2.xx.amazonaws.com")])
def test_region_down_skips_whole_region(monkeypatch, ec2, exc):
    seed_waste(ec2)
    fail_with(monkeypatch, 0, exc)
    findings, skipped = checks.run_all(make_clients("us-east-1"))
    assert findings == []
    assert [(s.region, s.check) for s in skipped] == [("us-east-1", "All checks")]


def test_read_only_violation_is_never_swallowed(monkeypatch):
    fail_with(monkeypatch, 3, ReadOnlyViolation("Blocked non-read AWS call: ReleaseAddress"))
    with pytest.raises(ReadOnlyViolation):
        checks.run_all(make_clients("us-east-1"))
