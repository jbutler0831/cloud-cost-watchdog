"""Render findings as a self-contained HTML page."""
from html import escape
from string import Template

PAGE = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Cloud Cost Watchdog report</title>
<style>
body{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#222}
.total{font-size:2.5rem;font-weight:700;color:#b00020;margin:.2rem 0}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:.5rem;border-bottom:1px solid #ddd;vertical-align:top}
td.cost{text-align:right;white-space:nowrap}
.muted{color:#666;font-size:.9rem}
</style>
</head>
<body>
<h1>Cloud Cost Watchdog</h1>
<p>Estimated waste per month: <span class="total">$total</span> ($yearly/year)</p>
<p class="muted">Account $account &middot; Region $region &middot; Generated $generated &middot; $count finding(s)</p>
$body
<p class="muted">All costs are estimates from us-east-1 list prices. Snapshot costs are an upper bound, because snapshots are incremental.</p>
</body>
</html>
""")

ROW = Template("<tr><td>$kind</td><td><code>$resource</code></td><td class=\"cost\">$cost</td><td>$detail</td><td>$fix</td></tr>")


def _money(x):
    return f"${x:,.2f}"


def render(findings, region, account_id, generated_at, min_cost=0.0):
    """Rows under min_cost are hidden from the table but still counted in the total."""
    findings = sorted(findings, key=lambda f: f.monthly_cost, reverse=True)
    shown = [f for f in findings if f.monthly_cost >= min_cost]
    hidden = len(findings) - len(shown)
    if shown:
        rows = "\n".join(
            ROW.substitute(
                kind=escape(f.kind),
                resource=escape(f.resource_id),
                cost=escape(_money(f.monthly_cost)),
                detail=escape(f.detail),
                fix=escape(f.fix),
            )
            for f in shown
        )
        body = (
            "<table>\n<thead><tr><th>Type</th><th>Resource</th><th>$/month</th>"
            "<th>Details</th><th>How to fix</th></tr></thead>\n<tbody>\n" + rows + "\n</tbody>\n</table>"
        )
    elif not findings:
        body = "<p>No waste found. 🎉</p>"
    else:
        body = ""
    if hidden:
        noun = "finding" if hidden == 1 else "findings"
        body += f'\n<p class="muted">{hidden} small {noun} under {escape(_money(min_cost))} hidden</p>'
    total = sum(f.monthly_cost for f in findings)
    return PAGE.substitute(
        total=escape(_money(total)),
        yearly=escape(_money(total * 12)),
        account=escape(str(account_id)),
        region=escape(region),
        generated=escape(generated_at.strftime("%Y-%m-%d %H:%M UTC")),
        count=len(findings),
        body=body,
    )
