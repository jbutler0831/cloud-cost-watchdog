"""Command line entry point: `watchdog scan --region us-east-1 --output report.html`."""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from botocore.exceptions import ClientError, NoCredentialsError, PartialCredentialsError

from .aws import make_client, make_clients
from .checks import run_all
from .report import render


def main(argv=None):
    parser = argparse.ArgumentParser(prog="watchdog", description="Find wasted AWS spend (read-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="Scan one region and write an HTML report.")
    scan.add_argument("--region", default="us-east-1", help="AWS region to scan (default: us-east-1)")
    scan.add_argument("--output", default="report.html", help="Where to write the report (default: report.html)")
    scan.add_argument("--min-cost", type=float, default=1.00, metavar="DOLLARS",
                      help="Hide findings under this $/month from the table (default: 1.00)")
    args = parser.parse_args(argv)
    if args.min_cost < 0:
        parser.error("--min-cost must be 0 or more")

    try:
        account = make_client(args.region, "sts").get_caller_identity()["Account"]
        findings = run_all(make_clients(args.region))
    except (NoCredentialsError, PartialCredentialsError):
        print("Error: no AWS credentials found. Run `aws configure` (or `aws sso login`) and try again.", file=sys.stderr)
        return 2
    except ClientError as e:
        err = e.response["Error"]
        print(f"Error from AWS: {err['Code']}: {err['Message']}", file=sys.stderr)
        print("Check that your credentials are valid and have the policy in iam/readonly-policy.json attached.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc)
    Path(args.output).write_text(render(findings, args.region, account, now, args.min_cost), encoding="utf-8")
    total = sum(f.monthly_cost for f in findings)
    print(f"{len(findings)} finding(s), estimated ${total:,.2f}/month wasted. Report: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
