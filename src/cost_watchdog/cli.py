"""Command line entry point: `watchdog scan` and `watchdog check-access`."""
import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError

from .access import check_access, format_table
from .aws import assume_role_session, make_client, make_clients
from .checks import list_regions, scan
from .report import render

ROLE_ARN = re.compile(r"^arn:aws[a-z-]*:iam::\d{12}:role/.+$")


def _parser():
    parser = argparse.ArgumentParser(prog="watchdog", description="Find wasted AWS spend (read-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    scan_p = sub.add_parser("scan", help="Scan and write an HTML report.")
    access_p = sub.add_parser("check-access", help="Check that every read permission the scan needs is granted.")
    for p in (scan_p, access_p):
        p.add_argument("--region", default="us-east-1", help="AWS region (default: us-east-1)")
        p.add_argument("--role-arn", help="Customer role to assume, e.g. arn:aws:iam::123456789012:role/CloudCostWatchdogAudit")
        p.add_argument("--external-id", help="External ID the customer put in the role's trust policy (required with --role-arn)")
    scan_p.add_argument("--all-regions", action="store_true", help="Scan every region enabled for the account")
    scan_p.add_argument("--output", default="report.html", help="Where to write the report (default: report.html)")
    scan_p.add_argument("--min-cost", type=float, default=1.00, metavar="DOLLARS",
                        help="Hide findings under this $/month from the table (default: 1.00)")
    scan_p.add_argument("--customer", help="Customer name shown in the report header")
    scan_p.add_argument("--prepared-by", help="Your name, shown in the report header")
    return parser


def _validate(parser, args):
    if args.role_arn and not ROLE_ARN.match(args.role_arn):
        parser.error("--role-arn must look like arn:aws:iam::123456789012:role/RoleName")
    if args.role_arn and not args.external_id:
        parser.error("--external-id is required with --role-arn")
    if args.external_id and not args.role_arn:
        parser.error("--external-id only makes sense with --role-arn")
    if args.command == "scan" and args.min_cost < 0:
        parser.error("--min-cost must be 0 or more")


def _scan(args, session):
    account = make_client(args.region, "sts", session).get_caller_identity()["Account"]
    regions = list_regions(make_client(args.region, "ec2", session)) if args.all_regions else [args.region]
    findings, skipped = scan(regions, session)
    now = datetime.now(timezone.utc)
    html = render(findings, regions, account, now, args.min_cost, skipped, args.customer, args.prepared_by)
    Path(args.output).write_text(html, encoding="utf-8")
    total = sum(f.monthly_cost for f in findings)
    note = f" {len(skipped)} check(s) skipped: see the report." if skipped else ""
    print(f"{len(findings)} finding(s) in {len(regions)} region(s), estimated ${total:,.2f}/month wasted. "
          f"Report: {args.output}.{note}")
    return 0


def _check_access(args, session):
    results = check_access(make_clients(args.region, session))
    print(format_table(results))
    return 0 if all(ok for _, ok, _ in results) else 1


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    _validate(parser, args)
    try:
        session = assume_role_session(args.role_arn, args.external_id, args.region) if args.role_arn else None
        return _check_access(args, session) if args.command == "check-access" else _scan(args, session)
    except (NoCredentialsError, PartialCredentialsError):
        print("Error: no AWS credentials found. Run `aws configure` (or `aws sso login`) and try again.", file=sys.stderr)
        return 2
    except ClientError as e:
        err = e.response["Error"]
        print(f"Error from AWS: {err['Code']}: {err['Message']}", file=sys.stderr)
        if args.role_arn:
            print("Check the role ARN and external ID, and that the role trusts your AWS account.", file=sys.stderr)
        else:
            print("Check that your credentials are valid and have the policy in iam/readonly-policy.json attached.", file=sys.stderr)
        return 2
    except BotoCoreError as e:
        print(f"Error talking to AWS: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
