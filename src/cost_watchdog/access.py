"""`watchdog check-access`: call each read action once and report pass/fail.

ACCESS_CHECKS must list exactly the actions in iam/readonly-policy.json (a test enforces it).
"""
from datetime import datetime, timedelta, timezone

from botocore.exceptions import BotoCoreError, ClientError

from .aws import ACCESS_DENIED_CODES

# A target group that does not exist: "not found" still proves the permission.
DUMMY_TARGET_GROUP = "arn:aws:elasticloadbalancing:us-east-1:000000000000:targetgroup/watchdog-check/0000000000000000"


def _metric_probe(cw):
    now = datetime.now(timezone.utc)
    return cw.get_metric_statistics(
        Namespace="AWS/EC2", MetricName="CPUUtilization", StartTime=now - timedelta(hours=1),
        EndTime=now, Period=3600, Statistics=["Average"],
    )


ACCESS_CHECKS = [
    ("ec2:DescribeInstances", "ec2", lambda c: c.describe_instances(MaxResults=5)),
    ("ec2:DescribeVolumes", "ec2", lambda c: c.describe_volumes(MaxResults=5)),
    ("ec2:DescribeSnapshots", "ec2", lambda c: c.describe_snapshots(OwnerIds=["self"], MaxResults=5)),
    ("ec2:DescribeImages", "ec2", lambda c: c.describe_images(Owners=["self"], MaxResults=5)),
    ("ec2:DescribeAddresses", "ec2", lambda c: c.describe_addresses()),
    ("ec2:DescribeNatGateways", "ec2", lambda c: c.describe_nat_gateways(MaxResults=5)),
    ("ec2:DescribeRegions", "ec2", lambda c: c.describe_regions()),
    ("elasticloadbalancing:DescribeLoadBalancers", "elbv2", lambda c: c.describe_load_balancers(PageSize=1)),
    ("elasticloadbalancing:DescribeTargetGroups", "elbv2", lambda c: c.describe_target_groups(PageSize=1)),
    ("elasticloadbalancing:DescribeTargetHealth", "elbv2", lambda c: c.describe_target_health(TargetGroupArn=DUMMY_TARGET_GROUP)),
    ("rds:DescribeDBInstances", "rds", lambda c: c.describe_db_instances(MaxRecords=20)),
    ("cloudwatch:GetMetricStatistics", "cloudwatch", _metric_probe),
    ("logs:DescribeLogGroups", "logs", lambda c: c.describe_log_groups(limit=1)),
]


def check_access(clients):
    """Returns [(action, passed, detail)]."""
    results = []
    for action, key, call in ACCESS_CHECKS:
        try:
            call(clients[key])
            results.append((action, True, "ok"))
        except ClientError as exc:
            error = exc.response.get("Error", {})
            code = error.get("Code", "")
            if code in ACCESS_DENIED_CODES:
                results.append((action, False, f"{code}: {error.get('Message', '')}"))
            else:  # e.g. TargetGroupNotFound: the call was authorised
                results.append((action, True, f"ok (AWS answered {code})"))
        except BotoCoreError as exc:
            results.append((action, False, f"{type(exc).__name__}: {exc}"))
    return results


def format_table(results):
    width = max(len(action) for action, _, _ in results)
    lines = [f"{'Permission':<{width}}  Result  Detail", f"{'-' * width}  ------  ------"]
    lines += [f"{action:<{width}}  {'PASS' if ok else 'FAIL':<6}  {detail}" for action, ok, detail in results]
    failed = sum(not ok for _, ok, _ in results)
    lines.append(f"\n{len(results) - failed}/{len(results)} permissions OK." + (f" {failed} missing." if failed else ""))
    return "\n".join(lines)
