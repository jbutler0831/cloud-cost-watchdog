import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from cost_watchdog.aws import ReadOnlyViolation, make_client
from cost_watchdog.checks import run_all

POLICY = Path(__file__).parent.parent / "iam" / "readonly-policy.json"


def test_write_call_is_blocked_and_nothing_changes(ec2, ami):
    inst = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1)["Instances"][0]["InstanceId"]
    client = make_client("us-east-1")
    with pytest.raises(ReadOnlyViolation):
        client.terminate_instances(InstanceIds=[inst])
    state = ec2.describe_instances(InstanceIds=[inst])["Reservations"][0]["Instances"][0]["State"]["Name"]
    assert state == "running"


def test_policy_matches_calls_the_scan_makes(ec2):
    client = make_client("us-east-1")
    called = set()
    client.meta.events.register("before-call.ec2", lambda model, **kw: called.add(f"ec2:{model.name}"))
    run_all(client, now=datetime.now(timezone.utc) + timedelta(days=1))
    policy = json.loads(POLICY.read_text())
    allowed = {a for stmt in policy["Statement"] for a in stmt["Action"]}
    assert called == allowed
