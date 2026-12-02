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
