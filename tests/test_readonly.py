import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import make_db
from cost_watchdog.aws import ReadOnlyViolation, make_client, make_clients
from cost_watchdog.access import ACCESS_CHECKS
from cost_watchdog.checks import list_regions, run_all

POLICY = Path(__file__).parent.parent / "iam" / "readonly-policy.json"
# Client key -> IAM action prefix (they differ for ELBv2).
IAM_PREFIX = {"ec2": "ec2", "elbv2": "elasticloadbalancing", "rds": "rds", "cloudwatch": "cloudwatch", "logs": "logs"}


def test_write_call_is_blocked_and_nothing_changes(ec2, ami):
    inst = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]
    client = make_client("us-east-1")
    with pytest.raises(ReadOnlyViolation):
        client.terminate_instances(InstanceIds=[inst])
    state = ec2.describe_instances(InstanceIds=[inst])["Reservations"][0]["Instances"][0]["State"]["Name"]
    assert state == "running"


def test_guard_covers_every_service():
    make_db("keep-me")
    clients = make_clients("us-east-1")
    with pytest.raises(ReadOnlyViolation):
        clients["rds"].delete_db_instance(DBInstanceIdentifier="keep-me", SkipFinalSnapshot=True)
    with pytest.raises(ReadOnlyViolation):
        clients["logs"].create_log_group(logGroupName="/nope")
    assert clients["rds"].describe_db_instances()["DBInstances"][0]["DBInstanceIdentifier"] == "keep-me"


def test_policy_matches_calls_the_scan_makes(full_account):
    clients = make_clients("us-east-1")
    called = set()
    for key, client in clients.items():
        event = f"before-call.{client.meta.service_model.service_id.hyphenize()}"
        client.meta.events.register(event, lambda model, _p=IAM_PREFIX[key], **kw: called.add(f"{_p}:{model.name}"))
    list_regions(clients["ec2"])
    _, skipped = run_all(clients, now=datetime.now(timezone.utc) + timedelta(days=8))
    assert skipped == []
    assert called == policy_actions()


def policy_actions():
    policy = json.loads(POLICY.read_text())
    return {a for stmt in policy["Statement"] for a in stmt["Action"]}


def test_check_access_list_matches_policy():
    assert [a for a, _, _ in ACCESS_CHECKS] and {a for a, _, _ in ACCESS_CHECKS} == policy_actions()
    assert len(ACCESS_CHECKS) == len(policy_actions())  # no duplicates


def test_policy_has_no_write_or_wildcard_actions():
    for action in policy_actions():
        assert "*" not in action
        assert action.split(":")[1].startswith(("Describe", "List", "Get"))


def test_assume_role_allowed_only_on_sts_and_other_sts_writes_blocked():
    sts = make_client("us-east-1", "sts")
    sts.assume_role(RoleArn="arn:aws:iam::111122223333:role/Audit", RoleSessionName="test", ExternalId="ext-id")  # allowed
    with pytest.raises(ReadOnlyViolation):
        sts.assume_role_with_web_identity(RoleArn="arn:aws:iam::111122223333:role/Audit", RoleSessionName="test", WebIdentityToken="x" * 10)
    with pytest.raises(ReadOnlyViolation):
        make_client("us-east-1", "iam").create_user(UserName="nope")


def test_clients_use_adaptive_retries():
    for client in make_clients("us-east-1").values():
        assert client.meta.config.retries["mode"] == "adaptive"
