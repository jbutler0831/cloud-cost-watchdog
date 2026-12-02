# Cloud Cost Watchdog

Finds wasted money in your AWS account and writes a one-page HTML report.
It only **reads** your account. It never changes or deletes anything.

![Example report: $74.00/month of estimated waste, findings sorted by cost with a fix for each](docs/report-demo.png)

*Example report from a fake demo account (see "Try it without an AWS account" below).*

It looks for:

| Waste | Why it costs money |
|---|---|
| Stopped EC2 instances | You still pay for their disks (EBS volumes). |
| Unattached EBS volumes | Disks nobody is using, still billed every month. |
| EBS snapshots older than 90 days | Old backups that are often forgotten. |
| Unused Elastic IPs | AWS charges for public IPs that are idle or attached to a stopped instance. |
| gp2 volumes that could be gp3 | gp3 is about 20% cheaper. The saving shown already pays for gp3 speed that matches gp2. |
| Load balancers with no healthy targets | You pay hourly for a load balancer that serves nothing. |
| Idle NAT gateways | Less than 1 GB of traffic in 7 days, but billed every hour. |
| Idle RDS databases | Zero connections in 7 days, but still billed for the instance and storage. |
| Log groups with no retention | Logs are kept, and billed, forever. |

## 1. Install

You need Python 3.10 or newer.

```bash
git clone <this repo> cloud-cost-watchdog
cd cloud-cost-watchdog
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## 2. Give it read-only access to AWS

1. Open the AWS Console, then **IAM**, then **Policies**, then **Create policy**.
2. Choose the **JSON** tab. Paste the contents of [`iam/readonly-policy.json`](iam/readonly-policy.json).
3. Name it `CloudCostWatchdogReadOnly` and save it.
4. Attach the policy to the user or role that will run the scan.

The policy allows only 12 read actions (`Describe*` plus `cloudwatch:GetMetricStatistics`). The tool also blocks any non-read AWS call in code, so it is protected twice.

Then log in on your computer. Use one of these:

- `aws sso login` (recommended if your company uses AWS SSO), or
- `aws configure` (asks for an access key).

Prefer SSO or an IAM role over long-lived access keys. Never paste keys into this tool: it has no option for that on purpose.

## 3. Run a scan

```bash
watchdog scan --region us-east-1 --output report.html
```

Findings under $1.00/month are hidden from the table, but still counted in the total. Change the cutoff with `--min-cost 5`, or show everything with `--min-cost 0`.

Open `report.html` in your browser. The total monthly waste is at the top. Below it, each finding is listed from most expensive to least, with a "How to fix" column.

If you see `Error: no AWS credentials found`, repeat step 2.
If you see `AccessDenied` or `UnauthorizedOperation`, the policy is not attached to the user you are logged in as.

## 4. Run it every week

Add a cron job (Mac or Linux). Run `crontab -e` and add this line. It scans every Monday at 08:00:

```
0 8 * * 1 cd /path/to/cloud-cost-watchdog && .venv/bin/watchdog scan --region us-east-1 --output report-$(date +\%F).html
```

## About the numbers

- All costs are **estimates** from us-east-1 list prices. Other regions differ by a few percent.
- Snapshot costs are an **upper bound**. AWS stores snapshots incrementally, so the real cost is often lower.
- Snapshots used by your own AMIs are skipped, because AWS will not let you delete them.
- NAT gateway and RDS checks look at the last 7 days of CloudWatch metrics. Databases younger than 7 days are skipped.
- Load balancer cost is the base hourly price only. Usage (LCU) charges are not included.
- RDS prices cover common MySQL/Postgres instance classes. Other classes show storage cost only.
- Log group cost is all data stored now. The real saving depends on the retention you choose.

## Keep the report private

The report contains your AWS account ID and resource IDs. Treat it as internal: do not post it publicly.

## Try it without an AWS account (developers)

```bash
pip install -e '.[dev]'
pytest                                  # all tests use a fake AWS (moto)

moto_server -p 5000 &                   # start a fake AWS
export AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=x
python scripts/seed_demo.py             # add sample waste
watchdog scan --output report.html
```
