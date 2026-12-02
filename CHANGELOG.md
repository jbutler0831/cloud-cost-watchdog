# Changelog

All notable changes to Cloud Cost Watchdog. Versions follow [Semantic Versioning](https://semver.org/).

## [1.2.0] - 2026-12-02

### Added
- **Cross-account audits:** `--role-arn` and `--external-id` assume a customer's read-only role through STS. `iam/customer-trust-policy.json` is the template the customer uses to create that role.
- **`watchdog check-access`:** calls every read action once, prints a pass/fail table, and exits `1` if any permission is missing.
- **`--all-regions`:** scans every region enabled for the account. The report gains a Region column and per-region subtotals.
- **Partial-failure tolerance:** each check runs on its own. Missing permissions, throttling and disabled regions become a "Skipped" section, plus a "total may be incomplete" banner, instead of a crash.
- **Adaptive retries** (botocore `adaptive` mode, 10 attempts) on every AWS client.
- **`--min-cost`** (default $1.00/month): smaller findings are hidden from the table, but still counted in the total.
- **Branded report:** `--customer` and `--prepared-by` in the header. Print CSS so "Save as PDF" keeps rows whole and repeats the table header on each page. The version is shown in the footer.

### Changed
- The IAM policy adds `ec2:DescribeRegions` (13 read actions in total). `sts:AssumeRole` runs on the auditor's side and is not in the customer policy.
- `run_all()` now returns `(findings, skipped)`.

### Security
- The read-only guard allows exactly one non-read call: `sts:AssumeRole`, on the STS client only. Any other write still raises `ReadOnlyViolation`, which is never swallowed by error handling.
- `--external-id` is required with `--role-arn`, to prevent the confused-deputy problem.

## [1.1.0] - 2026-12-02

### Added
- Checks for gp2 volumes that could be gp3, load balancers with no healthy targets, idle NAT gateways, idle RDS databases, and log groups with no retention.
- Yearly cost next to the monthly total, and the "Elastic IP on stopped instance" label.

## [1.0.0] - 2026-12-01

### Added
- Read-only scan for stopped EC2 instances, unattached EBS volumes, snapshots older than 90 days and unused Elastic IPs.
- HTML report sorted by cost, with a fix for each finding.
- `iam/readonly-policy.json`, and a test that keeps it equal to the calls the code makes.
