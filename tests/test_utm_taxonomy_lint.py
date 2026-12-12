"""Comprehensive unit tests for utm-taxonomy-lint."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from utm_taxonomy_lint.builder import build_utm_url
from utm_taxonomy_lint.cli import main
from utm_taxonomy_lint.extractor import (
    extract_from_csv,
    extract_from_html,
    extract_from_markdown,
)
from utm_taxonomy_lint.ga4 import classify_ga4_channel
from utm_taxonomy_lint.models import ExtractedURL, TaxonomyConfig
from utm_taxonomy_lint.rules import lint_urls, validate_url


class TestGA4ChannelClassifier(unittest.TestCase):
    def test_ga4_default_channel_groupings(self) -> None:
        self.assertEqual(classify_ga4_channel("google", "cpc").channel, "Paid Search")
        self.assertEqual(classify_ga4_channel("linkedin", "paid-social").channel, "Paid Social")
        self.assertEqual(classify_ga4_channel("linkedin", "organic-social").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("youtube", "paid-social").channel, "Paid Video")
        self.assertEqual(classify_ga4_channel("newsletter", "email").channel, "Email")
        self.assertEqual(classify_ga4_channel("partner", "referral").channel, "Referral")
        self.assertEqual(classify_ga4_channel("unknown-adnet", "cpc").channel, "Paid Other")
        self.assertEqual(classify_ga4_channel("event", "qr").channel, "Unassigned")
        self.assertEqual(classify_ga4_channel("(direct)", "(none)").channel, "Direct")


class TestExtractors(unittest.TestCase):
    def test_extract_markdown_skips_fenced_code_blocks_and_preserves_lines(self) -> None:
        md = (
            "# Launch\n"
            "Check [demo](https://example.com/demo?utm_source=linkedin&utm_medium=paid-social&utm_campaign=q2-launch).\n"
            "```text\n"
            "https://example.com/ignored?utm_source=BAD\n"
            "```\n"
            "Bare link: https://example.com/guide?utm_source=google&utm_medium=cpc&utm_campaign=q2-search\n"
        )
        items = extract_from_markdown(md, "post.md")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].location, "line 2")
        self.assertEqual(items[1].location, "line 6")

    def test_extract_html_links(self) -> None:
        html = '<html><body>\n<a href="https://example.com/a?utm_source=newsletter&utm_medium=email&utm_campaign=q2">Go</a>\n</body></html>'
        items = extract_from_html(html, "page.html", context="internal")
        self.assertEqual(len(items), 1)
        self.assertIn("line 2", items[0].location)
        self.assertEqual(items[0].context, "internal")

    def test_extract_structured_csv_columns(self) -> None:
        csv_text = (
            "base_url,utm_source,utm_medium,utm_campaign\n"
            "https://example.com/demo,linkedin,paid-social,2026-q2-launch\n"
        )
        items = extract_from_csv(csv_text, "sheet.csv")
        self.assertEqual(len(items), 1)
        self.assertIn("utm_source=linkedin", items[0].url)
        self.assertIn("utm_campaign=2026-q2-launch", items[0].url)


class TestValidationRules(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = TaxonomyConfig(
            allowed_sources=["google", "linkedin", "newsletter", "event"],
            allowed_mediums=["cpc", "paid-social", "email", "qr"],
            source_medium_pairs={
                "google": ["cpc"],
                "linkedin": ["paid-social"],
                "newsletter": ["email"],
                "event": ["qr"],
            },
            owned_domains=["example.com"],
        )

    def test_valid_url_passes_cleanly(self) -> None:
        item = ExtractedURL(
            url="https://example.com/demo?utm_source=linkedin&utm_medium=paid-social&utm_campaign=2026-q2-launch",
            source="test",
            location="line 1",
        )
        tracked, findings, channel = validate_url(item, self.cfg)
        self.assertTrue(tracked)
        self.assertEqual(findings, [])
        self.assertEqual(channel, "Paid Social")

    def test_catches_missing_params_bad_pair_case_spaces_and_regex(self) -> None:
        item = ExtractedURL(
            url="https://example.com/demo?utm_source=LinkedIn&utm_medium=cpc&utm_campaign=Spring%20Launch",
            source="test",
            location="line 1",
        )
        _, findings, _ = validate_url(item, self.cfg)
        ids = {f.rule_id for f in findings}
        self.assertIn("UT002", ids)
        self.assertIn("UT003", ids)
        self.assertIn("UT004", ids)

    def test_ga4_unassigned_rule_and_allowlist(self) -> None:
        item = ExtractedURL(
            url="https://example.com/booth?utm_source=event&utm_medium=qr&utm_campaign=2026-q2-summit",
            source="test",
            location="line 1",
        )
        _, findings, ch = validate_url(item, self.cfg)
        self.assertEqual(ch, "Unassigned")
        self.assertTrue(any(f.rule_id == "UT009" for f in findings))

        # Allowlisting 'qr' suppresses UT009
        cfg_allow = TaxonomyConfig(
            allowed_sources=["event"],
            allowed_mediums=["qr"],
            allow_unassigned_mediums=["qr"],
        )
        _, findings_ok, _ = validate_url(item, cfg_allow)
        self.assertEqual(findings_ok, [])

    def test_internal_utm_detection(self) -> None:
        item = ExtractedURL(
            url="https://example.com/pricing?utm_source=linkedin&utm_medium=paid-social&utm_campaign=hero-cta",
            source="nav.html",
            location="line 5",
            context="internal",
        )
        _, findings, _ = validate_url(item, self.cfg)
        self.assertTrue(any(f.rule_id == "UT005" for f in findings))

    def test_pii_in_url_detection(self) -> None:
        item = ExtractedURL(
            url="https://example.com/demo?utm_source=newsletter&utm_medium=email&utm_campaign=q2&ref=jane.doe@acme.io&phone=555-123-4567",
            source="email.html",
            location="line 10",
        )
        _, findings, _ = validate_url(item, self.cfg)
        pii_findings = [f for f in findings if f.rule_id == "UT006"]
        self.assertGreaterEqual(len(pii_findings), 2)

    def test_duplicate_typo_and_fragment_before_utm(self) -> None:
        item1 = ExtractedURL(
            url="http://example.com/a?utm_source=google&utm_source=linkedin&utm_medium=cpc&utm_campaign=q2&utm_soruce=x",
            source="test",
            location="line 1",
        )
        _, f1, _ = validate_url(item1, self.cfg)
        ids1 = {f.rule_id for f in f1}
        self.assertIn("UT007", ids1)
        self.assertIn("UT008", ids1)

        item2 = ExtractedURL(
            url="https://example.com/a#hero?utm_source=google&utm_medium=cpc&utm_campaign=q2",
            source="test",
            location="line 2",
        )
        _, f2, _ = validate_url(item2, self.cfg)
        self.assertTrue(any(f.rule_id == "UT008" for f in f2))

    def test_attribution_leakage_metric(self) -> None:
        items = [
            ExtractedURL("https://example.com/a?utm_source=linkedin&utm_medium=paid-social&utm_campaign=q2-ok", "s", "1"),
            ExtractedURL("https://example.com/b?utm_source=event&utm_medium=qr&utm_campaign=q2-booth", "s", "2"),
        ]
        rep = lint_urls(["s"], items, self.cfg)
        self.assertEqual(rep.tracked_urls, 2)
        self.assertEqual(rep.leaking_urls, 1)
        self.assertEqual(rep.leakage_pct, 50.0)
        self.assertEqual(rep.channel_breakdown["Paid Social"], 1)
        self.assertEqual(rep.channel_breakdown["Unassigned"], 1)


class TestBuilderAndCLI(unittest.TestCase):
    def test_safe_builder_enforces_taxonomy_infers_medium_and_strips_accents(self) -> None:
        cfg = TaxonomyConfig(
            allowed_sources=["linkedin", "newsletter"],
            allowed_mediums=["paid-social", "email"],
            source_medium_pairs={
                "linkedin": ["paid-social"],
                "newsletter": ["email"],
            },
        )
        # Auto-infer unambiguous medium + accent stripping
        res_infer = build_utm_url(
            "https://example.com/demo?plan=pro#signup",
            source="Newsletter",
            medium=None,
            campaign="Promoção de Verão 2026",
            config=cfg,
            normalize=True,
        )
        self.assertTrue(res_infer.valid)
        self.assertEqual(res_infer.inferred_medium, "email")
        self.assertEqual(res_infer.ga4_channel, "Email")
        self.assertIn("plan=pro", res_infer.url)
        self.assertIn("utm_medium=email", res_infer.url)
        self.assertIn("utm_campaign=promocao-de-verao-2026", res_infer.url)
        self.assertTrue(res_infer.url.endswith("#signup"))

        # Custom underscore separator
        cfg_under = TaxonomyConfig(
            allowed_sources=["linkedin"],
            allowed_mediums=["paid_social"],
            campaign_regex=r"^[a-z0-9]+(?:_[a-z0-9]+)*$",
        )
        res_under = build_utm_url(
            "https://example.com/demo",
            source="LinkedIn",
            medium="Paid Social",
            campaign="Q2 Launch",
            config=cfg_under,
            normalize=True,
            sep="_",
        )
        self.assertTrue(res_under.valid)
        self.assertIn("utm_campaign=q2_launch", res_under.url)

        # Without normalize, disallowed pair must fail
        res_bad = build_utm_url(
            "https://example.com/demo",
            source="linkedin",
            medium="cpc",
            campaign="2026-q2-launch",
            config=cfg,
            normalize=False,
        )
        self.assertFalse(res_bad.valid)
        self.assertTrue(any(f.rule_id == "UT002" for f in res_bad.findings))

    def test_cli_lint_channel_stdin_and_build(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        cfg_file = repo_root / "taxonomy.json.example"
        sample_csv = repo_root / "examples" / "campaigns_sample.csv"
        sample_html = repo_root / "examples" / "internal_nav_sample.html"

        # utm channel command
        buf_ch = io.StringIO()
        with redirect_stdout(buf_ch):
            rc_ch = main(["channel", "event", "qr", "--fail-unassigned"])
        self.assertEqual(rc_ch, 1)
        self.assertIn("Unassigned", buf_ch.getvalue())

        buf_ch2 = io.StringIO()
        with redirect_stdout(buf_ch2):
            rc_ch2 = main(["channel", "linkedin", "paid-social", "--format", "json"])
        self.assertEqual(rc_ch2, 0)
        self.assertEqual(json.loads(buf_ch2.getvalue())["ga4_channel"], "Paid Social")

        # Lint dirty CSV -> exit 1, valid JSON with leakage metric and GA4 channels
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["lint", str(sample_csv), "--config", str(cfg_file), "--format", "json"])
        self.assertEqual(rc, 1)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["verdict"], "FAIL")
        self.assertGreater(data["leakage_pct"], 0)
        self.assertIn("Unassigned", data["channel_breakdown"])

        # Lint internal HTML -> flags UT005
        buf_html = io.StringIO()
        with redirect_stdout(buf_html):
            rc_html = main(["lint", str(sample_html), "--config", str(cfg_file), "--context", "internal"])
        self.assertEqual(rc_html, 1)
        self.assertIn("UT005", buf_html.getvalue())

        # Lint clean URL via stdin -> exit 0
        clean_url = "https://example.com/demo?utm_source=linkedin&utm_medium=paid-social&utm_campaign=2026-q2-launch\n"
        buf_in = io.StringIO()
        with patch("sys.stdin", io.StringIO(clean_url)), redirect_stdout(buf_in):
            rc_in = main(["lint", "-", "--config", str(cfg_file), "--strict"])
        self.assertEqual(rc_in, 0)
        self.assertIn("PASS", buf_in.getvalue())

        # Safe build inferring medium for newsletter -> exit 0
        buf_b = io.StringIO()
        with redirect_stdout(buf_b):
            rc_b = main([
                "build",
                "--url", "https://example.com/demo",
                "--source", "newsletter",
                "--campaign", "2026-q2-digest",
                "--config", str(cfg_file),
            ])
        self.assertEqual(rc_b, 0)
        self.assertIn("utm_medium=email", buf_b.getvalue())

        # Unsafe build -> exit 1 with stderr explanation
        buf_err = io.StringIO()
        with redirect_stderr(buf_err):
            rc_bad = main([
                "build",
                "--url", "https://example.com/demo",
                "--source", "linkedin",
                "--medium", "cpc",
                "--campaign", "2026-q2-launch",
                "--config", str(cfg_file),
            ])
        self.assertEqual(rc_bad, 1)
        self.assertIn("UT002", buf_err.getvalue())

        # Init writes valid taxonomy.json
        with tempfile.TemporaryDirectory() as tmp:
            out_cfg = Path(tmp) / "taxonomy.json"
            buf_init = io.StringIO()
            with redirect_stdout(buf_init):
                rc_init = main(["init", "--output", str(out_cfg)])
            self.assertEqual(rc_init, 0)
            loaded = TaxonomyConfig.from_file(out_cfg)
            self.assertIn("linkedin", loaded.allowed_sources)


if __name__ == "__main__":
    unittest.main()
