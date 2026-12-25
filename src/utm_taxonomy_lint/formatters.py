"""Terminal, Markdown, and JSON formatters for utm-taxonomy-lint."""

from __future__ import annotations

import json

from .models import LintReport


def _md_escape(text: str) -> str:
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("|", "\\|")


def format_text(report: LintReport) -> str:
    """Render an ASCII-safe terminal report."""
    lines: list[str] = []
    lines.append("utm-taxonomy-lint report")
    lines.append("=" * 68)
    src_label = ", ".join(report.sources[:3]) + (f" (+{len(report.sources) - 3} more)" if len(report.sources) > 3 else "")
    lines.append(f"Sources         : {src_label or '<none>'}")
    lines.append(f"URLs Inspected  : {report.urls_checked} total ({report.tracked_urls} with UTM params)")
    lines.append(
        f"Verdict         : {report.verdict}  |  Compliance Score: {report.score}/100  |  "
        f"Attribution Leakage: {report.leakage_pct:.0f}% ({report.leaking_urls} leaking)"
    )
    if report.channel_breakdown:
        ch_str = ", ".join(f"{ch}: {cnt}" for ch, cnt in report.channel_breakdown.items())
        lines.append(f"GA4 Channels    : {ch_str}")
    lines.append("-" * 68)

    if report.urls_checked == 0:
        lines.append("[INFO] No URLs found to inspect.")
    elif not report.findings:
        lines.append("[PASS] All inspected URLs satisfy the taxonomy.json contract.")
    else:
        for f in report.findings:
            tag = {"ERROR": "ERR ", "WARNING": "WARN", "INFO": "INFO"}.get(f.severity, "INFO")
            param_part = f" [{f.param}]" if f.param else ""
            ch_part = f" -> GA4: {f.ga4_channel}" if f.ga4_channel else ""
            lines.append(f"[{tag}] {f.rule_id}{param_part} ({f.source} {f.location}{ch_part}): {f.message}")
            lines.append(f"       URL: {f.url}")
            lines.append(f"       -> {f.recommendation}")

    lines.append("-" * 68)
    lines.append(
        f"Summary: {report.error_count} error(s), {report.warning_count} warning(s), {report.info_count} info"
    )
    return "\n".join(lines) + "\n"


def format_markdown(report: LintReport) -> str:
    """Render a Markdown UTM compliance scorecard."""
    lines: list[str] = []
    lines.append("# UTM Taxonomy Lint Report")
    lines.append("")
    lines.append(f"- **URLs Inspected:** {report.urls_checked} total ({report.tracked_urls} tracked)")
    lines.append(
        f"- **Verdict:** **{report.verdict}** — Compliance Score: **{report.score}/100** | "
        f"Attribution Leakage: **{report.leakage_pct:.0f}%** ({report.leaking_urls} leaking)"
    )
    lines.append(
        f"- **Findings:** {report.error_count} error(s), {report.warning_count} warning(s), {report.info_count} info"
    )
    lines.append("")

    if report.channel_breakdown:
        lines.append("## Predicted GA4 Default Channel Grouping")
        lines.append("")
        lines.append("| GA4 Channel | Tracked Links |")
        lines.append("| :--- | :---: |")
        for ch, cnt in report.channel_breakdown.items():
            lines.append(f"| {_md_escape(ch)} | {cnt} |")
        lines.append("")

    if report.urls_checked == 0:
        lines.append("No URLs found to inspect.")
    elif not report.findings:
        lines.append("All inspected URLs satisfy the `taxonomy.json` contract.")
    else:
        lines.append("## Findings")
        lines.append("")
        lines.append("| Severity | Rule | Location | GA4 Channel | Parameter | Finding | Recommendation |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for f in report.findings:
            param = f"`{_md_escape(f.param)}`" if f.param else "—"
            ch = _md_escape(f.ga4_channel) if f.ga4_channel else "—"
            loc = f"`{_md_escape(f.source)}` ({_md_escape(f.location)})"
            msg = _md_escape(f.message)
            rec = _md_escape(f.recommendation)
            sev = _md_escape(f.severity)
            rule = _md_escape(f.rule_id)
            lines.append(f"| **{sev}** | `{rule}` | {loc} | {ch} | {param} | {msg} | {rec} |")
    lines.append("")
    return "\n".join(lines)


def format_json(report: LintReport) -> str:
    """Render structured JSON output."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"
