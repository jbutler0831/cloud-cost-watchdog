"""AWS client creation with a hard read-only guard."""
import boto3

READ_PREFIXES = ("Describe", "List", "Get")


class ReadOnlyViolation(RuntimeError):
    """Raised when code tries to call a non-read AWS API."""


def _guard(model, **kwargs):
    if not model.name.startswith(READ_PREFIXES):
        raise ReadOnlyViolation(f"Blocked non-read AWS call: {model.name}")


def make_client(region, service="ec2"):
    """Client from the default credential chain. Any write/delete call raises before it is sent."""
    client = boto3.client(service, region_name=region)
    client.meta.events.register(f"before-call.{client.meta.service_model.service_id.hyphenize()}", _guard)
    return client


SERVICES = ("ec2", "elbv2", "rds", "cloudwatch", "logs")


def make_clients(region):
    """One guarded client per service the checks use."""
    return {service: make_client(region, service) for service in SERVICES}
