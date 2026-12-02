from datetime import datetime, timezone

from cost_watchdog.checks import Finding
from cost_watchdog.report import render

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def f(cost, rid="vol-1"):
    return Finding("Unattached EBS volume", rid, "us-east-1", cost, "detail", "Delete it.")


def test_total_at_top_and_sorted():
    html = render([f(1.50, "small"), f(10.00, "big")], "us-east-1", "123456789012", NOW)
    assert "$11.50" in html
    assert "$138.00/year" in html
    assert html.index("$11.50") < html.index("<table>")
    assert html.index("big") < html.index("small")
    assert "Delete it." in html


def test_values_are_escaped():
    html = render([f(1.0, "<script>alert(1)</script>")], "us-east-1", "123", NOW)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_empty_state():
    html = render([], "us-east-1", "123", NOW)
    assert "No waste found" in html
    assert "$0.00" in html
    assert "$0.00/year" in html
