"""Monthly cost estimates.

shortcut: us-east-1 list prices only, upgrade to the AWS Pricing API when there are multi-region customers.
"""

EBS_GB_MONTH = {
    "gp2": 0.10,
    "gp3": 0.08,
    "io1": 0.125,
    "io2": 0.125,
    "st1": 0.045,
    "sc1": 0.015,
    "standard": 0.05,
}
SNAPSHOT_GB_MONTH = 0.05
PUBLIC_IPV4_HOUR = 0.005
HOURS_PER_MONTH = 720


def volume_monthly(size_gb, volume_type):
    # Unknown or new volume types fall back to gp2, the most common price.
    return round(size_gb * EBS_GB_MONTH.get(volume_type, EBS_GB_MONTH["gp2"]), 2)


def snapshot_monthly(size_gb):
    return round(size_gb * SNAPSHOT_GB_MONTH, 2)


def eip_monthly():
    return round(PUBLIC_IPV4_HOUR * HOURS_PER_MONTH, 2)


# gp3 baseline is 3000 IOPS / 125 MB/s; extra performance costs money.
GP3_IOPS_MONTH = 0.005
GP3_MBPS_MONTH = 0.04
GP3_BASE_IOPS = 3000
GP2_THROUGHPUT_EXTRA_MBPS = 125  # gp2 > 170 GB reaches 250 MB/s, gp3 baseline is 125

LB_HOUR = 0.0225  # ALB/NLB base hourly, excludes LCU charges
NAT_HOUR = 0.045
LOGS_STORED_GB_MONTH = 0.03
RDS_STORAGE_GB_MONTH = 0.115

# shortcut: MySQL/Postgres us-east-1 prices for common classes only, upgrade to the Pricing API with multi-engine customers.
RDS_HOUR = {
    "db.t3.micro": 0.017,
    "db.t3.small": 0.034,
    "db.t3.medium": 0.068,
    "db.t3.large": 0.136,
    "db.t4g.micro": 0.016,
    "db.t4g.small": 0.032,
    "db.t4g.medium": 0.065,
    "db.m5.large": 0.171,
    "db.m5.xlarge": 0.342,
    "db.r5.large": 0.25,
}


def gp3_savings(size_gb):
    """Monthly saving from gp2 to gp3, after paying for gp3 IOPS/throughput that match gp2."""
    gp2_iops = min(max(3 * size_gb, 100), 16000)
    extra_iops = max(0, gp2_iops - GP3_BASE_IOPS) * GP3_IOPS_MONTH
    extra_throughput = GP2_THROUGHPUT_EXTRA_MBPS * GP3_MBPS_MONTH if size_gb > 170 else 0
    raw = size_gb * (EBS_GB_MONTH["gp2"] - EBS_GB_MONTH["gp3"])
    return round(raw - extra_iops - extra_throughput, 2)


def lb_monthly():
    return round(LB_HOUR * HOURS_PER_MONTH, 2)


def nat_monthly():
    return round(NAT_HOUR * HOURS_PER_MONTH, 2)


def rds_instance_monthly(instance_class, multi_az):
    """None when the class is not in the table."""
    hourly = RDS_HOUR.get(instance_class)
    if hourly is None:
        return None
    return round(hourly * HOURS_PER_MONTH * (2 if multi_az else 1), 2)


def rds_storage_monthly(size_gb):
    return round(size_gb * RDS_STORAGE_GB_MONTH, 2)


def logs_monthly(stored_bytes):
    return round(stored_bytes / 1e9 * LOGS_STORED_GB_MONTH, 2)
