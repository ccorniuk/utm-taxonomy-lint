"""Command-line interface for utm-taxonomy-lint (`utm` / `utm-taxonomy-lint`)."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from . import __version__
from .builder import build_utm_url
from .extractor import extract_targets
from .formatters import format_json, format_markdown, format_text
from .ga4 import classify_ga4_channel
from .models import DEFAULT_SOURCE_MEDIUM_PAIRS, RULE_CATALOG, TaxonomyConfig
from .rules import lint_urls


def _write_output(text: str, output_path: str | None) -> None:
    if output_path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _load_config(config_path: str | None) -> TaxonomyConfig:
    if config_path:
        return TaxonomyConfig.from_file(Path(config_path))
    default_local = Path("taxonomy.json")
    if default_local.is_file():
        return TaxonomyConfig.from_file(default_local)
    return TaxonomyConfig()


def _print_rules() -> None:
    print("utm-taxonomy-lint built-in rules")
    print("=" * 68)
    for rule_id, meta in RULE_CATALOG.items():
        print(f"{rule_id} [{meta['severity']:4s}] ({meta['category']}): {meta['summary']}")


def _cmd_lint(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)
    if args.owned_domain:
        cfg.owned_domains = list(dict.fromkeys(cfg.owned_domains + args.owned_domain))

    sources, extracted = extract_targets(
        args.targets,
        input_format=args.input_format,
        context=args.context,
        source_domain=args.source_domain or "",
    )
    report = lint_urls(sources, extracted, cfg, require_utm=args.require_utm)

    if args.format == "json":
        rendered = format_json(report)
    elif args.format == "markdown":
        rendered = format_markdown(report)
    else:
        rendered = format_text(report)

    _write_output(rendered, args.output)

    if args.min_score is not None and report.score < args.min_score:
        return 1
    if report.error_count > 0:
        return 1
    if args.strict and report.warning_count > 0:
        return 1
    return 0


def _cmd_channel(args: argparse.Namespace) -> int:
    first = args.source_or_url.strip()
    source = ""
    medium = args.medium or ""
    campaign = args.campaign or ""

    is_url_or_qs = first.lower().startswith(("http://", "https://")) or (
        "utm_" in first.lower() and "=" in first
    )
    if is_url_or_qs:
        parsed = urlsplit(first)
        query_str = parsed.query if parsed.query else first.lstrip("?")
        pairs = {k.lower(): v for k, v in parse_qsl(query_str, keep_blank_values=True)}
        source = pairs.get("utm_source", "")
        medium = pairs.get("utm_medium") or medium
        campaign = pairs.get("utm_campaign") or campaign
    else:
        source = first

    res = classify_ga4_channel(source, medium, campaign)
    if args.format == "json":
        payload = {
            "utm_source": source,
            "utm_medium": medium,
            "utm_campaign": campaign,
            "ga4_channel": res.channel,
            "reason": res.reason,
        }
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    else:
        print(f"{res.channel}  ({res.reason})")
    return 1 if (args.fail_unassigned and res.channel == "Unassigned") else 0


def _cmd_build(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)

    if args.csv:
        csv_path = Path(args.csv)
        if not csv_path.is_file():
            raise FileNotFoundError(f"Campaign CSV not found: {csv_path}")
        reader = csv.DictReader(io.StringIO(csv_path.read_text(encoding="utf-8-sig")))
        if not reader.fieldnames:
            raise ValueError(f"Empty CSV file: {csv_path}")

        rows_out: list[dict[str, str]] = []
        any_invalid = False
        for row_idx, raw in enumerate(reader, start=2):
            row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k is not None}
            base_url = row.get("url") or row.get("base_url") or row.get("landing_page") or ""
            try:
                res = build_utm_url(
                    base_url,
                    source=row.get("utm_source") or row.get("source") or "",
                    medium=row.get("utm_medium") or row.get("medium") or None,
                    campaign=row.get("utm_campaign") or row.get("campaign") or "",
                    content=row.get("utm_content") or row.get("content") or None,
                    term=row.get("utm_term") or row.get("term") or None,
                    utm_id=row.get("utm_id") or None,
                    config=cfg,
                    normalize=args.normalize,
                    sep=args.sep,
                )
            except ValueError as exc:
                any_invalid = True
                sys.stderr.write(f"[ERR ] row {row_idx} URL: {exc}\n")
                rows_out.append(
                    {
                        "row": str(row_idx),
                        "valid": "false",
                        "ga4_channel": "",
                        "built_url": "",
                        "errors": str(exc),
                    }
                )
                continue

            if not res.valid:
                any_invalid = True
            for f in res.findings:
                tag = "ERR " if f.severity == "ERROR" else "WARN"
                sys.stderr.write(f"[{tag}] row {row_idx} {f.rule_id}: {f.message} -> {f.recommendation}\n")
            rows_out.append(
                {
                    "row": str(row_idx),
                    "valid": "true" if res.valid else "false",
                    "ga4_channel": res.ga4_channel or "",
                    "built_url": res.url if res.valid else "",
                    "errors": "; ".join(f"{f.rule_id}: {f.message}" for f in res.findings if f.severity == "ERROR"),
                }
            )

        if args.format == "json":
            _write_output(json.dumps(rows_out, indent=2, ensure_ascii=False) + "\n", args.output)
        else:
            out_buf = io.StringIO()
            writer = csv.DictWriter(out_buf, fieldnames=["row", "valid", "ga4_channel", "built_url", "errors"])
            writer.writeheader()
            writer.writerows(rows_out)
            _write_output(out_buf.getvalue(), args.output)
        return 1 if any_invalid else 0

    if not args.url:
        sys.stderr.write("Error: Provide --url (or --csv for batch builds).\n")
        return 2

    result = build_utm_url(
        args.url,
        source=args.source or "",
        medium=args.medium,
        campaign=args.campaign or "",
        content=args.content,
        term=args.term,
        utm_id=args.utm_id,
        config=cfg,
        normalize=args.normalize,
        sep=args.sep,
    )

    if args.format == "json":
        payload = {
            "valid": result.valid,
            "url": result.url if result.valid else None,
            "candidate_url": result.url,
            "ga4_channel": result.ga4_channel,
            "inferred_medium": result.inferred_medium,
            "findings": [f.to_dict() for f in result.findings],
        }
        _write_output(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", args.output)
        return 0 if result.valid else 1

    if not result.valid:
        sys.stderr.write("Refused to build URL — taxonomy.json validation failed:\n")
        for f in result.findings:
            tag = "ERR " if f.severity == "ERROR" else "WARN"
            sys.stderr.write(f"[{tag}] {f.rule_id}: {f.message}\n")
            sys.stderr.write(f"       -> {f.recommendation}\n")
        return 1

    for f in result.findings:
        if f.severity == "WARNING":
            sys.stderr.write(f"[WARN] {f.rule_id}: {f.message}\n")
            sys.stderr.write(f"       -> {f.recommendation}\n")

    if args.verbose:
        if result.inferred_medium:
            sys.stderr.write(f"Note: inferred utm_medium='{result.inferred_medium}' from taxonomy.json source_medium_pairs.\n")
        if result.ga4_channel:
            sys.stderr.write(f"GA4 Channel: {result.ga4_channel}\n")

    _write_output(result.url + "\n", args.output)
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.output)
    if target.exists() and not args.force:
        sys.stderr.write(f"Config already exists: {target} (pass --force to overwrite)\n")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    sample = TaxonomyConfig(
        source_medium_pairs=dict(DEFAULT_SOURCE_MEDIUM_PAIRS),
        owned_domains=["example.com"],
        allow_unassigned_mediums=["qr", "event", "partner"],
    )
    target.write_text(json.dumps(sample.to_dict(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote sample taxonomy contract to {target}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="utm-taxonomy-lint",
        description="Deterministic campaign URL, CSV, Markdown, and HTML UTM validator + GA4 channel predictor + safe `utm build` CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--list-rules", action="store_true", help="List all built-in UTM lint rules and exit.")

    sub = parser.add_subparsers(dest="command")

    # lint subcommand
    p_lint = sub.add_parser("lint", help="Validate campaign URLs, CSVs, Markdown, HTML, or '-' stdin.")
    p_lint.add_argument("targets", nargs="+", help="URL(s), file path(s), directory path(s), or '-' for stdin.")
    p_lint.add_argument("--config", help="Path to taxonomy.json contract (auto-loads ./taxonomy.json if present).")
    p_lint.add_argument("--input-format", choices=["auto", "url", "csv", "markdown", "html"], default="auto")
    p_lint.add_argument(
        "--context",
        choices=["external", "internal"],
        default="external",
        help="Treat scanned links as external campaign links or internal site links (flags UT005).",
    )
    p_lint.add_argument("--source-domain", help="Domain of the page hosting the links (auto-detects internal UTMs).")
    p_lint.add_argument("--owned-domain", action="append", default=[], help="Owned domain(s) to check for internal UTMs or required UTMs.")
    p_lint.add_argument("--require-utm", action="store_true", help="Require UTM params on all external/owned-domain links.")
    p_lint.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    p_lint.add_argument("--output", help="Write report to a file instead of stdout.")
    p_lint.add_argument("--strict", action="store_true", help="Exit 1 on warnings as well as errors.")
    p_lint.add_argument("--min-score", type=int, default=None, help="Exit 1 if compliance score is below this threshold.")
    p_lint.set_defaults(func=_cmd_lint)

    # channel subcommand
    p_chan = sub.add_parser("channel", help="Predict the GA4 Default Channel Grouping for a URL or source/medium pair.")
    p_chan.add_argument("source_or_url", help="Full campaign URL or utm_source value.")
    p_chan.add_argument("medium", nargs="?", default="", help="utm_medium value (when first argument is utm_source).")
    p_chan.add_argument("--campaign", default="", help="Optional utm_campaign value (e.g. shopping/cross-network rules).")
    p_chan.add_argument("--format", choices=["text", "json"], default="text")
    p_chan.add_argument("--fail-unassigned", action="store_true", help="Exit 1 if GA4 classifies the link as Unassigned.")
    p_chan.set_defaults(func=_cmd_channel)

    # build subcommand
    p_build = sub.add_parser("build", help="Safely build validated UTM URLs enforced by taxonomy.json.")
    p_build.add_argument("--url", help="Destination landing page URL (e.g. https://example.com/demo).")
    p_build.add_argument("--source", help="utm_source value.")
    p_build.add_argument("--medium", help="utm_medium value (auto-inferred if taxonomy.json maps source to one medium).")
    p_build.add_argument("--campaign", help="utm_campaign value.")
    p_build.add_argument("--content", help="Optional utm_content value.")
    p_build.add_argument("--term", help="Optional utm_term value.")
    p_build.add_argument("--id", dest="utm_id", help="Optional utm_id value.")
    p_build.add_argument("--csv", help="Batch-build validated URLs from a CSV (columns: url, utm_source, utm_medium, utm_campaign, ...).")
    p_build.add_argument("--normalize", action="store_true", help="Lowercase, strip accents, and normalize spaces/delimiters before validating.")
    p_build.add_argument("--sep", choices=["-", "_"], default="-", help="Word separator when --normalize is set (default: '-').")
    p_build.add_argument("--config", help="Path to taxonomy.json contract.")
    p_build.add_argument("--format", choices=["text", "json"], default="text")
    p_build.add_argument("--verbose", action="store_true", help="Print inferred medium and predicted GA4 channel to stderr.")
    p_build.add_argument("--output", help="Write built URL(s) to a file instead of stdout.")
    p_build.set_defaults(func=_cmd_build)

    # init subcommand
    p_init = sub.add_parser("init", help="Generate a starter taxonomy.json contract.")
    p_init.add_argument("--output", default="taxonomy.json", help="Destination path (default: taxonomy.json).")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing taxonomy.json.")
    p_init.set_defaults(func=_cmd_init)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_rules:
        _print_rules()
        return 0

    if not getattr(args, "command", None):
        parser.print_help()
        return 0

    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, re.error) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
