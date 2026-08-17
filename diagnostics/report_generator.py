"""
Report Generator - Produces HTML and PDF installation reports.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

REPORTS_DIR = Path("reports")


class ReportGenerator:
    """Generates HTML (and optionally PDF) installation reports."""

    def __init__(self, orchestrator=None):
        self.orchestrator = orchestrator
        REPORTS_DIR.mkdir(exist_ok=True)

    def generate(self) -> Tuple[Optional[Path], Optional[Path]]:
        """Generate both HTML and (optionally) PDF reports. Returns (html_path, pdf_path)."""
        if not self.orchestrator:
            return None, None

        summary = self.orchestrator.resume.get_summary()
        html_content = self.generate_html_content(summary)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        html_path = REPORTS_DIR / f"hadoop-doctor-report-{timestamp}.html"
        html_path.write_text(html_content, encoding="utf-8")
        logger.info(f"HTML report: {html_path}")

        pdf_path = self._try_generate_pdf(html_path)
        return html_path, pdf_path

    def generate_html_content(self, summary: Dict[str, Any]) -> str:
        """Build HTML report from summary dict."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        state = summary.get("current_state", "UNKNOWN")
        is_success = state == "COMPLETE"
        status_color = "#4EC94E" if is_success else "#E05252"
        status_text = "✓ SUCCESSFUL" if is_success else "✗ FAILED / INCOMPLETE"

        completed = summary.get("completed_steps", [])
        failed = summary.get("failed_steps", [])
        repairs = summary.get("repairs_applied", [])
        errors = summary.get("errors", [])
        elapsed = summary.get("total_duration") or summary.get("elapsed", "—")
        started = summary.get("started_at", "—")

        # Cluster URLs
        cluster = summary.get("cluster_status", {})
        urls = cluster.get("urls", {
            "namenode": "http://localhost:9870",
            "yarn": "http://localhost:8088",
            "history": "http://localhost:8188",
            "datanode": "http://localhost:9864",
        })
        endpoints = cluster.get("endpoints", {})

        def step_rows(steps):
            return "".join(
                f"<tr><td>✓</td><td style='color:#4EC94E'>{s.replace('_', ' ').title()}</td></tr>"
                for s in steps
            )

        def fail_rows(steps):
            return "".join(
                f"<tr><td>✗</td><td style='color:#E05252'>{s.replace('_', ' ').title()}</td></tr>"
                for s in steps
            )

        def repair_rows(rep_list):
            return "".join(
                f"<tr><td>🔧</td><td>{r.get('description', r)}</td><td>{r.get('time', '')}</td></tr>"
                for r in rep_list
            )

        def error_rows(err_list):
            return "".join(
                f"<tr><td>{e.get('state', '')}</td><td>{e.get('error', '')[:200]}</td><td>{e.get('time', '')}</td></tr>"
                for e in err_list
            )

        def endpoint_rows(ep_dict):
            rows = ""
            for name, data in ep_dict.items():
                ok = data.get("ok", False)
                code = data.get("status_code", "—")
                ms = f"{data.get('response_ms', 0):.0f}ms"
                color = "#4EC94E" if ok else "#E05252"
                rows += f"<tr><td>{name}</td><td style='color:{color}'>{'✓' if ok else '✗'}</td><td>{code}</td><td>{ms}</td></tr>"
            return rows

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Hadoop Doctor — Installation Report</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: 'Segoe UI', sans-serif; background: #1A1D23; color: #ABB2BF; padding: 30px; }}
  h1 {{ color: #E5C07B; font-size: 24px; margin-bottom: 4px; }}
  h2 {{ color: #61AFEF; font-size: 16px; margin: 24px 0 10px; border-bottom: 1px solid #3A3F4B; padding-bottom: 6px; }}
  .badge {{ display: inline-block; padding: 4px 14px; border-radius: 20px; font-weight: bold; color: white; background: {status_color}; }}
  .meta {{ color: #5C6370; font-size: 12px; margin: 6px 0 20px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 16px; }}
  th {{ background: #22262E; color: #61AFEF; text-align: left; padding: 8px 12px; font-size: 12px; }}
  td {{ padding: 7px 12px; border-bottom: 1px solid #2C313A; font-size: 13px; }}
  tr:hover td {{ background: #22262E; }}
  .url {{ color: #56B6C2; text-decoration: none; }}
  .url:hover {{ text-decoration: underline; }}
  .section {{ background: #1E2127; border: 1px solid #3A3F4B; border-radius: 8px; padding: 16px; margin-bottom: 20px; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .kv {{ display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid #2C313A; }}
  .kv-key {{ color: #5C6370; font-size: 12px; }}
  .kv-val {{ color: #ABB2BF; font-size: 13px; font-weight: bold; }}
</style>
</head>
<body>
<h1>🐘 Hadoop Doctor — Installation Report</h1>
<p class="meta">Generated: {now}</p>
<p><span class="badge">{status_text}</span></p>

<h2>Summary</h2>
<div class="section">
  <div class="grid">
    <div>
      <div class="kv"><span class="kv-key">Status</span><span class="kv-val">{state}</span></div>
      <div class="kv"><span class="kv-key">Started</span><span class="kv-val">{started}</span></div>
      <div class="kv"><span class="kv-key">Duration</span><span class="kv-val">{elapsed}</span></div>
      <div class="kv"><span class="kv-key">Completed Steps</span><span class="kv-val">{len(completed)}</span></div>
    </div>
    <div>
      <div class="kv"><span class="kv-key">Failed Steps</span><span class="kv-val" style="color:#E05252">{len(failed)}</span></div>
      <div class="kv"><span class="kv-key">Repairs Applied</span><span class="kv-val" style="color:#C678DD">{len(repairs)}</span></div>
      <div class="kv"><span class="kv-key">Errors Encountered</span><span class="kv-val" style="color:#E05252">{len(errors)}</span></div>
      <div class="kv"><span class="kv-key">Progress</span><span class="kv-val">{summary.get('progress_percent', 0)}%</span></div>
    </div>
  </div>
</div>

<h2>Cluster URLs</h2>
<div class="section">
  {''.join(f'<div class="kv"><span class="kv-key">{k.title()}</span><a class="url" href="{v}">{v}</a></div>' for k, v in urls.items())}
</div>

<h2>Endpoint Health</h2>
<div class="section">
<table>
  <tr><th>Endpoint</th><th>Status</th><th>HTTP Code</th><th>Response Time</th></tr>
  {endpoint_rows(endpoints) or '<tr><td colspan="4" style="color:#5C6370">No endpoint data</td></tr>'}
</table>
</div>

<h2>Completed Steps ({len(completed)})</h2>
<div class="section">
<table>
  <tr><th>Icon</th><th>Step</th></tr>
  {step_rows(completed) or '<tr><td colspan="2" style="color:#5C6370">None</td></tr>'}
</table>
</div>

{"" if not failed else f'''
<h2>Failed Steps ({len(failed)})</h2>
<div class="section">
<table>
  <tr><th>Icon</th><th>Step</th></tr>
  {fail_rows(failed)}
</table>
</div>
'''}

{"" if not repairs else f'''
<h2>Repairs Applied ({len(repairs)})</h2>
<div class="section">
<table>
  <tr><th>Icon</th><th>Description</th><th>Time</th></tr>
  {repair_rows(repairs)}
</table>
</div>
'''}

{"" if not errors else f'''
<h2>Errors ({len(errors)})</h2>
<div class="section">
<table>
  <tr><th>State</th><th>Error</th><th>Time</th></tr>
  {error_rows(errors)}
</table>
</div>
'''}

<p style="color:#3A3F4B; font-size:11px; margin-top:30px; text-align:center;">
  Hadoop Doctor v1.0.0 — Generated {now}
</p>
</body>
</html>"""
        return html

    def _try_generate_pdf(self, html_path: Path) -> Optional[Path]:
        """Attempt to convert HTML to PDF using weasyprint or pdfkit."""
        pdf_path = html_path.with_suffix(".pdf")
        try:
            import weasyprint  # type: ignore
            weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
            logger.info(f"PDF report: {pdf_path}")
            return pdf_path
        except ImportError:
            pass
        try:
            import pdfkit  # type: ignore
            pdfkit.from_file(str(html_path), str(pdf_path))
            return pdf_path
        except Exception:
            pass
        return None
