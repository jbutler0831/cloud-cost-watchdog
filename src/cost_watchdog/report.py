"""Render findings as a self-contained, print-friendly HTML page."""
from collections import defaultdict
from html import escape
from importlib.metadata import PackageNotFoundError, version

CSS = """body{font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#222}
.total{font-size:2.5rem;font-weight:700;color:#b00020}
.muted{color:#666;font-size:.9rem} .warn{background:#fff4ce;border-left:4px solid #e0a800;padding:.5rem .75rem}
table{border-collapse:collapse;width:100%} th,td{text-align:left;padding:.5rem;border-bottom:1px solid #ddd;vertical-align:top}
td.cost{text-align:right;white-space:nowrap} code{word-break:break-all}
@page{margin:12mm}
@media print{body{max-width:none;margin:0;padding:0;font-size:10pt} .total{font-size:20pt}
tr{break-inside:avoid;page-break-inside:avoid} thead{display:table-header-group} h2{break-after:avoid}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}}"""


def _money(x):
    return f"${x:,.2f}"


def _version():
    try:
        return version("cloud-cost-watchdog")
    except PackageNotFoundError:
        return "dev"


def _table(headers, rows):
    head = "".join(f"<th>{h}</th>" for h in headers)
    return f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n" + "\n".join(rows) + "\n</tbody>\n</table>"


def render(findings, region, account_id, generated_at, min_cost=0.0, skipped=(), customer=None, prepared_by=None):
    """region: one region name or a list. Rows under min_cost are hidden but still counted in the total."""
    regions = [region] if isinstance(region, str) else list(region)
    multi = len(regions) > 1
    findings = sorted(findings, key=lambda f: f.monthly_cost, reverse=True)
    shown = [f for f in findings if f.monthly_cost >= min_cost]
    hidden = len(findings) - len(shown)
    total = sum(f.monthly_cost for f in findings)
    e = escape

    title = f"AWS cost audit: {customer}" if customer else "Cloud Cost Watchdog report"
    out = [
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        f"<title>{e(title)}</title>", f"<style>\n{CSS}\n</style>", "</head>", "<body>",
        f"<h1>{e(title)}</h1>",
    ]
    if prepared_by:
        out.append(f"<p>Prepared by <strong>{e(prepared_by)}</strong> &middot; {e(generated_at.strftime('%d %B %Y'))}</p>")
    out.append(f'<p>Estimated waste per month: <span class="total">{e(_money(total))}</span> ({e(_money(total * 12))}/year)</p>')
    if skipped:
        out.append(f'<p class="warn">Total may be incomplete: {len(skipped)} check(s) skipped. See "Skipped" below.</p>')
    out.append(
        f'<p class="muted">Account {e(str(account_id))} &middot; {"Regions" if multi else "Region"} {e(", ".join(regions))}'
        f' &middot; Generated {e(generated_at.strftime("%Y-%m-%d %H:%M UTC"))} &middot; {len(findings)} finding(s)</p>'
    )
    if multi and findings:
        by_region = defaultdict(float)
        for f in findings:
            by_region[f.region] += f.monthly_cost
        parts = [f"{e(r)} {e(_money(c))}" for r, c in sorted(by_region.items(), key=lambda kv: -kv[1])]
        out.append(f'<p class="muted">By region: {" &middot; ".join(parts)}</p>')

    if shown:
        headers = (["Region"] if multi else []) + ["Type", "Resource", "$/month", "Details", "How to fix"]
        rows = [
            "<tr>" + (f"<td>{e(f.region)}</td>" if multi else "")
            + f'<td>{e(f.kind)}</td><td><code>{e(f.resource_id)}</code></td><td class="cost">{e(_money(f.monthly_cost))}</td>'
            + f"<td>{e(f.detail)}</td><td>{e(f.fix)}</td></tr>"
            for f in shown
        ]
        out.append(_table(headers, rows))
    elif not findings:
        out.append("<p>No waste found. 🎉</p>")
    if hidden:
        noun = "finding" if hidden == 1 else "findings"
        out.append(f'<p class="muted">{hidden} small {noun} under {e(_money(min_cost))} hidden</p>')

    if skipped:
        out.append("<h2>Skipped</h2>")
        out.append(_table(["Region", "Check", "Reason"], [
            f"<tr><td>{e(s.region)}</td><td>{e(s.check)}</td><td>{e(s.reason)}</td></tr>" for s in skipped
        ]))

    out += [
        '<p class="muted">All costs are estimates from us-east-1 list prices. Snapshot costs are an upper bound, '
        "because snapshots are incremental. This scan used read-only access and changed nothing.</p>",
        f'<p class="muted">Cloud Cost Watchdog {e(_version())}</p>',
        "</body>", "</html>", "",
    ]
    return "\n".join(out)
