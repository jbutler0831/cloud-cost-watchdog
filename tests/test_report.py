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


def test_min_cost_hides_small_rows_but_keeps_total():
    findings = [f(10.00, "big"), f(0.80, "tiny-a"), f(0.16, "tiny-b"), f(0.00, "tiny-c")]
    html = render(findings, "us-east-1", "123", NOW, min_cost=1.00)
    assert "big" in html
    assert "tiny-a" not in html and "tiny-b" not in html and "tiny-c" not in html
    assert "3 small findings under $1.00 hidden" in html
    assert "$10.96" in html  # total still counts hidden findings


def test_min_cost_singular_and_boundary():
    html = render([f(1.00, "edge"), f(0.50, "tiny")], "us-east-1", "123", NOW, min_cost=1.00)
    assert "edge" in html  # exactly min_cost is shown
    assert "1 small finding under $1.00 hidden" in html


def test_all_findings_hidden_is_not_no_waste():
    html = render([f(0.10, "tiny")], "us-east-1", "123", NOW, min_cost=1.00)
    assert "No waste found" not in html
    assert "<table>" not in html
    assert "1 small finding under $1.00 hidden" in html


def test_no_hidden_line_when_nothing_hidden():
    assert "hidden" not in render([f(5.00)], "us-east-1", "123", NOW, min_cost=1.00)


from cost_watchdog.checks import Skipped


def test_branded_header_is_escaped():
    html = render([f(5.0)], "us-east-1", "123", NOW, customer="<b>Evil</b> & Co", prepared_by="A <i>B</i>")
    assert "AWS cost audit: &lt;b&gt;Evil&lt;/b&gt; &amp; Co" in html
    assert "Prepared by <strong>A &lt;i&gt;B&lt;/i&gt;</strong> &middot; 01 December 2026" in html
    assert "<b>Evil" not in html


def test_unbranded_header_default():
    html = render([f(5.0)], "us-east-1", "123", NOW)
    assert "<h1>Cloud Cost Watchdog report</h1>" in html
    assert "Prepared by" not in html


def test_print_css_keeps_rows_whole_and_repeats_header():
    html = render([f(5.0)], "us-east-1", "123", NOW)
    assert "@media print" in html
    assert "tr{break-inside:avoid" in html
    assert "thead{display:table-header-group}" in html
    assert "@page{margin:12mm}" in html


def test_skipped_section_and_banner():
    skipped = [Skipped("us-east-1", "Idle RDS databases", "Missing permission: <rds:DescribeDBInstances>")]
    html = render([f(5.0)], "us-east-1", "123", NOW, skipped=skipped)
    assert "Total may be incomplete: 1 check(s) skipped" in html
    assert "<h2>Skipped</h2>" in html
    assert "Missing permission: &lt;rds:DescribeDBInstances&gt;" in html


def test_no_skipped_section_when_complete():
    html = render([f(5.0)], "us-east-1", "123", NOW)
    assert "Skipped" not in html and "incomplete" not in html


def test_single_region_has_no_region_column():
    html = render([f(5.0)], ["us-east-1"], "123", NOW)
    assert "<th>Region</th>" not in html and "By region" not in html


def test_footer_shows_version():
    assert "Cloud Cost Watchdog 1.2.0" in render([], "us-east-1", "123", NOW)
