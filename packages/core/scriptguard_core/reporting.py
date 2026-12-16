"""Report serializers: stable JSON, self-contained HTML, and human summary."""

from __future__ import annotations

import html
import json
from typing import Any

from .models import CheckStatus, Finding, Report, Severity


def report_to_json(report: Report) -> str:
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)


def status_label(status: CheckStatus | str) -> str:
    value = status.value if isinstance(status, CheckStatus) else str(status)
    return {
        "PASS": "Pass",
        "FAIL": "Fail",
        "WARNING": "Warning",
        "NOT_TESTED": "Not tested",
    }.get(value, value)


def summary_finding_line(finding: Finding) -> str:
    return f"[{finding.severity.value}] {finding.code} ({finding.check_id}): {finding.title}"


def report_to_summary(report: Report) -> str:
    lines: list[str] = []
    lines.append(f"SCRIPTGUARD report — {status_label(report.status).upper()}")
    lines.append(f"Complete verification: {'yes' if report.complete else 'no'}")
    lines.append(f"Document: {report.primary.filename} ({report.primary.format.upper()}, {report.primary.size_bytes:,} bytes)")
    lines.append(f"SHA-256: {report.primary.sha256}")
    lines.append(f"Generated: {report.generated_at}")
    lines.append(f"Verification scope: {report.verification_scope}")
    lines.append(f"Primary script: {report.language.primary_script}")
    lines.append(f"Extraction: {report.extraction.format.upper()} — {report.extraction.text_char_count:,} characters, {report.extraction.method}")
    if report.extraction.needs_ocr:
        lines.append("OCR: required (not performed)")
    lines.append("")
    lines.append("Checks:")
    for check in report.checks:
        optional = "" if check.required else " (optional)"
        lines.append(f"  {check.status.value:<10} {check.id}{optional}: {check.summary}")
    lines.append("")
    if report.findings:
        lines.append(f"Findings ({len(report.findings)}):")
        for finding in report.findings:
            lines.append(f"  {summary_finding_line(finding)}")
    else:
        lines.append("Findings (0): none")
    if report.recommended_actions:
        lines.append("")
        lines.append("Recommended actions:")
        for index, action in enumerate(report.recommended_actions, start=1):
            lines.append(f"  {index}. {action}")
    if report.unsupported_checks:
        lines.append("")
        lines.append("Not implemented / out of scope:")
        for item in report.unsupported_checks:
            title = item.get("title") or item.get("id") or "unsupported"
            lines.append(f"  - {title}: {item.get('reason', '')}")
    return "\n".join(lines) + "\n"


def _escape(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _evidence_list(evidence: list[Any]) -> str:
    if not evidence:
        return ""
    items = "".join(
        f"<li><span class=\"ev-label\">{_escape(e.label)}</span><span class=\"ev-value\">{_escape(e.value)}</span></li>"
        for e in evidence
    )
    return f"<ul class=\"evidence\">{items}</ul>"


def report_to_html(report: Report) -> str:
    """Render a standalone HTML report. All dynamic content is escaped."""
    css = """
:root { color-scheme: dark; --bg:#0b1014; --panel:#11191f; --line:#24323c; --text:#e7eef2; --muted:#93a4b0;
  --pass:#37d3a2; --fail:#ff6b6b; --warn:#f1b657; --nt:#9aa9b5; --info:#6fb7ff; --accent:#4ee0c1; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:15px/1.55 "Segoe UI", ui-sans-serif, system-ui, sans-serif; }
main { max-width: 1120px; margin: 0 auto; padding: 36px 24px 64px; }
header { display:flex; flex-wrap:wrap; gap:18px; align-items:flex-start; justify-content:space-between; border-bottom:1px solid var(--line); padding-bottom:20px; }
h1 { font-size: 24px; margin:0 0 4px; letter-spacing:-.01em; }
h2 { font-size: 16px; margin: 30px 0 12px; letter-spacing:.01em; }
.sub { color:var(--muted); font-size:13px; margin:0; }
.badge { display:inline-flex; align-items:center; padding:6px 12px; border-radius:999px; font-weight:700; font-size:12px; letter-spacing:.08em; border:1px solid currentColor; }
.badge.PASS { color:var(--pass); } .badge.FAIL { color:var(--fail); } .badge.WARNING { color:var(--warn); } .badge.NOT_TESTED { color:var(--nt); }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:12px; margin-top:18px; }
.card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
.card .k { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.08em; }
.card .v { margin-top:4px; font-size:14px; overflow-wrap:anywhere; }
table { width:100%; border-collapse:collapse; background:var(--panel); border:1px solid var(--line); border-radius:12px; overflow:hidden; }
th, td { text-align:left; vertical-align:top; padding:10px 12px; border-bottom:1px solid var(--line); font-size:13px; }
th { color:var(--muted); font-weight:600; font-size:11px; text-transform:uppercase; letter-spacing:.07em; background:#0e161c; }
tr:last-child td { border-bottom:none; }
.status { font-weight:700; font-size:11px; letter-spacing:.06em; white-space:nowrap; }
.status.PASS { color:var(--pass); } .status.FAIL { color:var(--fail); } .status.WARNING { color:var(--warn); } .status.NOT_TESTED { color:var(--nt); }
.finding { background:var(--panel); border:1px solid var(--line); border-left:4px solid var(--nt); border-radius:10px; padding:14px 16px; margin-bottom:10px; }
.finding.FAIL { border-left-color:var(--fail); } .finding.WARNING { border-left-color:var(--warn); } .finding.INFO { border-left-color:var(--info); }
.finding h3 { margin:0 0 4px; font-size:14px; }
.finding .meta { color:var(--muted); font-size:12px; margin-bottom:6px; }
.finding p { margin:6px 0; }
ul.evidence { margin:8px 0 0; padding:0; list-style:none; display:grid; gap:4px; }
ul.evidence li { display:flex; flex-wrap:wrap; gap:8px; font-size:12px; }
.ev-label { color:var(--accent); font-family:ui-monospace,Consolas,monospace; }
.ev-value { font-family:ui-monospace,Consolas,monospace; overflow-wrap:anywhere; }
code { font-family:ui-monospace,Consolas,monospace; font-size:12px; overflow-wrap:anywhere; }
ol.actions { padding-left:22px; } ol.actions li { margin:5px 0; }
.muted { color:var(--muted); }
footer { margin-top:36px; color:var(--muted); font-size:12px; border-top:1px solid var(--line); padding-top:14px; }
@media print { :root { color-scheme: light; --bg:#fff; --panel:#fff; --line:#d5dce1; --text:#141b20; --muted:#55636d; } body { background:#fff; } }
"""
    checks_rows = "".join(
        "<tr>"
        f"<td><span class=\"status {_escape(c.status.value)}\">{_escape(c.status.value)}</span></td>"
        f"<td><strong>{_escape(c.title)}</strong><br><span class=\"muted\">{_escape(c.id)}{'' if c.required else ' · optional'}</span></td>"
        f"<td>{_escape(c.summary)}{_evidence_list(c.evidence)}</td>"
        "</tr>"
        for c in report.checks
    )
    finding_blocks = "".join(
        f"<article class=\"finding {_escape(f.severity.value)}\">"
        f"<h3>{_escape(f.title)}</h3>"
        f"<div class=\"meta\">{_escape(f.severity.value)} · <code>{_escape(f.code)}</code> · check <code>{_escape(f.check_id)}</code></div>"
        f"<p>{_escape(f.message)}</p>"
        f"{_evidence_list(f.evidence)}"
        + (f"<p class=\"muted\"><strong>Suggested next step:</strong> {_escape(f.recommendation)}</p>" if f.recommendation else "")
        + "</article>"
        for f in report.findings
    ) or "<p class=\"muted\">No findings were produced by the checks that ran.</p>"
    actions_html = (
        "<h2>Recommended actions</h2><ol class=\"actions\">"
        + "".join(f"<li>{_escape(a)}</li>" for a in report.recommended_actions)
        + "</ol>"
        if report.recommended_actions
        else ""
    )
    unsupported_html = (
        "<h2>Not implemented / out of scope</h2><table><thead><tr><th>Area</th><th>Reason</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td>{_escape(item.get('title') or item.get('id'))}</td><td>{_escape(item.get('reason'))}</td></tr>"
            for item in report.unsupported_checks
        )
        + "</tbody></table>"
        if report.unsupported_checks
        else ""
    )
    inputs_html = "".join(
        f"<tr><td><code>{_escape(i.role)}</code></td><td>{_escape(i.filename)}</td><td>{_escape(i.format.upper())}</td>"
        f"<td>{i.size_bytes:,}</td><td><code>{_escape(i.sha256[:16])}…</code></td></tr>"
        for i in report.inputs
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SCRIPTGUARD report — {_escape(report.primary.filename)}</title>
<style>{css}</style>
</head>
<body>
<main>
<header>
  <div>
    <p class="sub">SCRIPTGUARD · {_escape(report.schema_version)}</p>
    <h1>{_escape(report.primary.filename)}</h1>
    <p class="sub">{_escape(report.verification_scope)}</p>
  </div>
  <div>
    <span class="badge {_escape(report.status.value)}">{_escape(report.status.value)}</span>
    <p class="sub" style="margin-top:8px;text-align:right">Complete verification: <strong>{'yes' if report.complete else 'no'}</strong></p>
  </div>
</header>
<section class="grid">
  <div class="card"><div class="k">Primary format</div><div class="v">{_escape(report.primary.format.upper())}</div></div>
  <div class="card"><div class="k">Extraction</div><div class="v">{report.extraction.text_char_count:,} characters{' · OCR required' if report.extraction.needs_ocr else ''}</div></div>
  <div class="card"><div class="k">Primary script</div><div class="v">{_escape(report.language.primary_script)}</div></div>
  <div class="card"><div class="k">Generated</div><div class="v">{_escape(report.generated_at)}</div></div>
  <div class="card"><div class="k">Engine</div><div class="v">{_escape(report.engine.get('name', 'scriptguard'))} {_escape(report.engine.get('version', ''))}</div></div>
  <div class="card"><div class="k">Findings</div><div class="v">{len(report.findings)}</div></div>
</section>
<h2>Inputs</h2>
<table>
<thead><tr><th>Role</th><th>File</th><th>Format</th><th>Bytes</th><th>SHA-256</th></tr></thead>
<tbody>{inputs_html}</tbody>
</table>
<h2>Checks</h2>
<table>
<thead><tr><th>Status</th><th>Check</th><th>Summary &amp; evidence</th></tr></thead>
<tbody>{checks_rows}</tbody>
</table>
<h2>Findings</h2>
{finding_blocks}
{actions_html}
{unsupported_html}
<footer>
Generated by {_escape(report.engine.get('name', 'scriptguard'))} {_escape(report.engine.get('version', ''))}. Deterministic, evidence-backed checks only. A PASS with complete=no means some required checks were not tested. Findings marked NOTICE/INFO or low confidence? Each finding lists severity, check id, code, and evidence above.
</footer>
</main>
</body>
</html>
"""
