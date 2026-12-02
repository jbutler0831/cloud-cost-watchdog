import json
from pathlib import Path

IAM = Path(__file__).parent.parent / "iam"


def test_trust_policy_requires_external_id_and_one_principal():
    policy = json.loads((IAM / "customer-trust-policy.json").read_text())
    [stmt] = policy["Statement"]
    assert stmt["Effect"] == "Allow"
    assert stmt["Action"] == "sts:AssumeRole"
    assert stmt["Principal"] == {"AWS": "arn:aws:iam::<AUDITOR_ACCOUNT_ID>:root"}
    assert stmt["Condition"] == {"StringEquals": {"sts:ExternalId": "<EXTERNAL_ID>"}}


def test_assume_role_is_not_in_customer_read_policy():
    actions = json.loads((IAM / "readonly-policy.json").read_text())["Statement"][0]["Action"]
    assert not any(a.startswith("sts:") for a in actions)
