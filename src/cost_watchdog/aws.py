"""AWS sessions and clients, with a hard read-only guard."""
import boto3
from botocore.config import Config

READ_PREFIXES = ("Describe", "List", "Get")
SESSION_NAME = "cloud-cost-watchdog"  # shows up in the customer's CloudTrail
RETRY_CONFIG = Config(retries={"mode": "adaptive", "max_attempts": 10})
SERVICES = ("ec2", "elbv2", "rds", "cloudwatch", "logs")

ACCESS_DENIED_CODES = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "AuthorizationError"}
THROTTLE_CODES = {"Throttling", "ThrottlingException", "RequestLimitExceeded"}
REGION_DOWN_CODES = {"AuthFailure", "UnrecognizedClientException", "InvalidClientTokenId", "OptInRequired"}


class ReadOnlyViolation(RuntimeError):
    """Raised when code tries to call a non-read AWS API."""


def _guard(model, **kwargs):
    if model.name.startswith(READ_PREFIXES):
        return
    # AssumeRole runs with the auditor's own credentials and changes nothing in the customer account.
    if model.name == "AssumeRole" and model.service_model.service_name == "sts":
        return
    raise ReadOnlyViolation(f"Blocked non-read AWS call: {model.name}")


def make_client(region, service="ec2", session=None):
    """Guarded client. session=None uses the default credential chain."""
    client = (session or boto3).client(service, region_name=region, config=RETRY_CONFIG)
    client.meta.events.register(f"before-call.{client.meta.service_model.service_id.hyphenize()}", _guard)
    return client


def make_clients(region, session=None):
    """One guarded client per service the checks use."""
    return {service: make_client(region, service, session) for service in SERVICES}


def assume_role_session(role_arn, external_id, region):
    """Session with the customer's role credentials.

    shortcut: no credential refresh, 1 h session; upgrade to RefreshableCredentials if a scan ever takes > 1 h.
    """
    creds = make_client(region, "sts").assume_role(
        RoleArn=role_arn,
        RoleSessionName=SESSION_NAME,
        ExternalId=external_id,
        DurationSeconds=3600,
    )["Credentials"]
    return boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
