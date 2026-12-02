import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import make_db
from cost_watchdog.aws import ReadOnlyViolation, make_client, make_clients
from cost_watchdog.checks import run_all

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
    run_all(clients, now=datetime.now(timezone.utc) + timedelta(days=8))
    policy = json.loads(POLICY.read_text())
    allowed = {a for stmt in policy["Statement"] for a in stmt["Action"]}
    assert called == allowed
