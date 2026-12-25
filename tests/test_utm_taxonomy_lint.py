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


class TestRegressionFixes(unittest.TestCase):
    def test_fault12_ga4_shopping_campaign_regex(self) -> None:
        # Must NOT match 'workshop', 'photoshop', 'bishop', 'barbershop'
        self.assertEqual(classify_ga4_channel("hubspot", "email", "2026-q2-workshop").channel, "Email")
        self.assertEqual(classify_ga4_channel("google", "cpc", "2026-q2-workshop").channel, "Paid Search")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "photoshop-tips").channel, "Email")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "bishop-event").channel, "Email")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "barbershop-promo").channel, "Email")
        # Must still match real shop/eshop/shopping campaigns
        self.assertEqual(classify_ga4_channel("hubspot", "email", "spring-shop").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("google", "cpc", "eshop-promo").channel, "Paid Shopping")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "my_shop").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "online-shopping").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("hubspot", "email", "shop").channel, "Organic Shopping")

    def test_fault13_ut005_ga4_accurate_wording(self) -> None:
        from utm_taxonomy_lint.models import RULE_CATALOG

        cfg = TaxonomyConfig(owned_domains=["example.com"])
        item = ExtractedURL(
            "https://example.com/pricing?utm_source=google&utm_medium=cpc&utm_campaign=hero",
            "nav.html",
            "line 3",
            context="internal",
        )
        _, findings, _ = validate_url(item, cfg)
        ut005 = [f for f in findings if f.rule_id == "UT005"]
        self.assertEqual(len(ut005), 1)
        self.assertIn("overwrite", ut005[0].message.lower())
        self.assertIn("without starting a new ga4 session", ut005[0].message.lower())
        self.assertNotIn("breaks sessions", ut005[0].message.lower())
        self.assertNotIn("break ga4", RULE_CATALOG["UT005"]["summary"].lower())
        self.assertIn("overwrite", RULE_CATALOG["UT005"]["summary"].lower())

    def test_fault14_domain_normalization_and_expanded_ga4_sources(self) -> None:
        self.assertEqual(classify_ga4_channel("linkedin.com", "paid-social").channel, "Paid Social")
        self.assertEqual(classify_ga4_channel("www.linkedin.com", "paid-social").channel, "Paid Social")
        self.assertEqual(classify_ga4_channel("google.com", "cpc").channel, "Paid Search")
        self.assertEqual(classify_ga4_channel("google.co.uk", "cpc").channel, "Paid Search")
        self.assertEqual(classify_ga4_channel("facebook.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("m.facebook.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("l.facebook.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("lm.facebook.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("business.facebook.com", "paid-social").channel, "Paid Social")
        self.assertEqual(classify_ga4_channel("mobile.twitter.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("youtube.com", "video").channel, "Organic Video")
        self.assertEqual(classify_ga4_channel("youtu.be", "referral").channel, "Organic Video")
        self.assertEqual(classify_ga4_channel("amazon.com", "referral").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("shop.app", "referral").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("lnkd.in", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("t.co", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("bsky.app", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("tiktok.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("duckduckgo.com", "referral").channel, "Organic Search")
        self.assertEqual(classify_ga4_channel("ecosia.org", "referral").channel, "Organic Search")
        self.assertEqual(classify_ga4_channel("vimeo.com", "referral").channel, "Organic Video")
        self.assertEqual(classify_ga4_channel("etsy.com", "referral").channel, "Organic Shopping")
        # Must NOT collapse unrelated subdomains or prefix lookalikes
        self.assertEqual(classify_ga4_channel("google.example.com", "cpc").channel, "Paid Other")
        self.assertEqual(classify_ga4_channel("evilgoogle.com", "cpc").channel, "Paid Other")
        # Official GA4 PDF lists stripe, stripe.com, and checkout.stripe.com under
        # SOURCE_CATEGORY_SHOPPING, so Stripe referrals classify as Organic Shopping.
        self.assertEqual(classify_ga4_channel("stripe", "referral").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("stripe.com", "referral").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("checkout.stripe.com", "referral").channel, "Organic Shopping")
        # Not in Google's official PDF: meta stays Paid Other, github stays Referral.
        self.assertEqual(classify_ga4_channel("meta", "paid-social").channel, "Paid Other")
        self.assertEqual(classify_ga4_channel("github", "referral").channel, "Referral")

    def test_official_ga4_pdf_source_categories(self) -> None:
        from utm_taxonomy_lint.ga4_sources import (
            GA4_SEARCH_SOURCES,
            GA4_SHOPPING_SOURCES,
            GA4_SOCIAL_SOURCES,
            GA4_VIDEO_SOURCES,
        )

        # Exact counts extracted from Google's official GA4 Source Categories PDF.
        self.assertEqual(len(GA4_SEARCH_SOURCES), 129)
        self.assertEqual(len(GA4_SOCIAL_SOURCES), 592)
        self.assertEqual(len(GA4_SHOPPING_SOURCES), 52)
        self.assertEqual(len(GA4_VIDEO_SOURCES), 46)
        self.assertEqual(
            len(GA4_SEARCH_SOURCES)
            + len(GA4_SOCIAL_SOURCES)
            + len(GA4_SHOPPING_SOURCES)
            + len(GA4_VIDEO_SOURCES),
            819,
        )
        # Obscure official entries across all 4 categories.
        # Social
        self.assertEqual(classify_ga4_channel("askubuntu.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("artstation.com", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("ameblo.jp", "referral").channel, "Organic Social")
        self.assertEqual(classify_ga4_channel("google+", "referral").channel, "Organic Social")
        # Search
        self.assertEqual(classify_ga4_channel("biglobe.ne.jp", "referral").channel, "Organic Search")
        self.assertEqual(classify_ga4_channel("yandex.ru", "referral").channel, "Organic Search")
        self.assertEqual(classify_ga4_channel("rakuten.co.jp", "referral").channel, "Organic Search")
        # Video
        self.assertEqual(classify_ga4_channel("wistia.com", "referral").channel, "Organic Video")
        self.assertEqual(classify_ga4_channel("youku.com", "referral").channel, "Organic Video")
        # Shopping
        self.assertEqual(classify_ga4_channel("walmart.com", "referral").channel, "Organic Shopping")
        self.assertEqual(classify_ga4_channel("apps.shopify.com", "referral").channel, "Organic Shopping")
        # AI Assistant default channel rule
        self.assertEqual(classify_ga4_channel("chatgpt.com", "ai-assistant").channel, "AI Assistant")
        # All official source entries must already be lowercase and stripped
        all_official = (
            GA4_SEARCH_SOURCES
            | GA4_SOCIAL_SOURCES
            | GA4_SHOPPING_SOURCES
            | GA4_VIDEO_SOURCES
        )
        self.assertTrue(all(s == s.lower().strip() for s in all_official))
        # Explicit truth checks on meta & stripe
        self.assertNotIn("meta", GA4_SOCIAL_SOURCES)
        self.assertIn("stripe", GA4_SHOPPING_SOURCES)
        self.assertIn("stripe.com", GA4_SHOPPING_SOURCES)
        self.assertIn("checkout.stripe.com", GA4_SHOPPING_SOURCES)

    def test_modern_social_aliases_and_reason_strings(self) -> None:
        # bluesky and bsky.app must classify identically for referral and cpc
        for med, expected in (("referral", "Organic Social"), ("cpc", "Paid Social")):
            channels = {classify_ga4_channel(src, med).channel for src in ("bluesky", "bsky.app")}
            self.assertEqual(channels, {expected})
        for src in ("threads", "threads.net", "mastodon"):
            self.assertEqual(classify_ga4_channel(src, "referral").channel, "Organic Social")
            self.assertEqual(classify_ga4_channel(src, "cpc").channel, "Paid Social")

        # Reason strings distinguish source match vs. medium match accurately
        self.assertEqual(
            classify_ga4_channel("artstation.com", "referral").reason,
            "Social source 'artstation.com'.",
        )
        self.assertEqual(
            classify_ga4_channel("example.com", "social").reason,
            "Social medium 'social'.",
        )
        self.assertEqual(
            classify_ga4_channel("wistia.com", "referral").reason,
            "Video source 'wistia.com'.",
        )
        self.assertEqual(
            classify_ga4_channel("example.com", "video").reason,
            "Video medium 'video'.",
        )
        self.assertEqual(
            classify_ga4_channel("duckduckgo.com", "referral").reason,
            "Search source 'duckduckgo'.",
        )
        self.assertEqual(
            classify_ga4_channel("example.com", "organic").reason,
            "Medium 'organic'.",
        )

        # Default taxonomy allows Google's official 'ai-assistant' medium (no UT002)
        self.assertIn("ai-assistant", TaxonomyConfig().allowed_mediums)
        _, fs, ch = validate_url(
            ExtractedURL(
                "https://example.com/?utm_source=chatgpt.com&utm_medium=ai-assistant&utm_campaign=q2",
                "t",
                "1",
            ),
            TaxonomyConfig(allowed_sources=["chatgpt.com"]),
        )
        self.assertEqual(ch, "AI Assistant")
        self.assertFalse(any(f.rule_id == "UT002" for f in fs))

    def test_ga4_direct_and_mobile_push_rules(self) -> None:
        self.assertEqual(classify_ga4_channel("(direct)", "(none)").channel, "Direct")
        self.assertEqual(classify_ga4_channel("(direct)", "(not set)").channel, "Direct")
        self.assertEqual(classify_ga4_channel("", "").channel, "Direct")
        # Literal 'direct / none' is Unassigned in GA4
        self.assertEqual(classify_ga4_channel("direct", "none").channel, "Unassigned")
        self.assertEqual(classify_ga4_channel("direct", "(none)").channel, "Unassigned")
        # Mobile push rules
        self.assertEqual(classify_ga4_channel("app", "push-notification").channel, "Mobile Push Notifications")
        self.assertEqual(classify_ga4_channel("app", "mobile-alert").channel, "Mobile Push Notifications")
        self.assertEqual(classify_ga4_channel("app", "web_push").channel, "Mobile Push Notifications")
        self.assertEqual(classify_ga4_channel("firebase", "event").channel, "Mobile Push Notifications")
        self.assertEqual(classify_ga4_channel("notfirebase", "event").channel, "Unassigned")

    def test_init_starter_taxonomy_does_not_self_fail_ut009(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_cfg = Path(tmp) / "nested" / "dir" / "taxonomy.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["init", "--output", str(out_cfg)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_cfg.is_file())
            cfg = TaxonomyConfig.from_file(out_cfg)
            self.assertNotIn("meta", cfg.source_medium_pairs)
            self.assertIn("facebook", cfg.source_medium_pairs)
            self.assertIn("instagram", cfg.source_medium_pairs)
            for src in ("event", "partner", "direct-mail"):
                for med in ("qr", "event", "partner"):
                    item = ExtractedURL(
                        f"https://example.com/?utm_source={src}&utm_medium={med}&utm_campaign=q2-test",
                        "t",
                        "1",
                    )
                    _, findings, _ = validate_url(item, cfg)
                    self.assertFalse(any(f.rule_id == "UT009" for f in findings), f"{src}/{med} failed UT009")

    def test_taxonomy_utf8_bom_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "taxonomy.json"
            p.write_text("\ufeff" + json.dumps({"allowed_sources": ["linkedin"]}), encoding="utf-8")
            cfg = TaxonomyConfig.from_file(p)
            self.assertEqual(cfg.allowed_sources, ["linkedin"])

    def test_markdown_extractor_linked_images_html_unescape_parens_and_schemes(self) -> None:
        md = (
            "[![alt](https://img.example.com/banner.png)](https://example.com/landing?utm_source=linkedin&amp;utm_medium=paid-social&amp;utm_campaign=q2)\n"
            '<a href="https://example.com/html?utm_source=google&amp;utm_medium=cpc&amp;utm_campaign=q2">go</a>\n'
            "[wiki](https://en.wikipedia.org/wiki/Foo_(bar))\n"
            "[bad](JAVASCRIPT:alert(1)?utm_source=x)\n"
            "Bare wiki: https://en.wikipedia.org/wiki/Baz_(qux).\n"
            "Wrapped: (https://example.com/wrapped?utm_source=a)\n"
            "![plain](https://img.example.com/only-img.png)\n"
        )
        items = extract_from_markdown(md, "doc.md")
        urls = [i.url for i in items]
        self.assertIn("https://example.com/landing?utm_source=linkedin&utm_medium=paid-social&utm_campaign=q2", urls)
        self.assertNotIn("https://img.example.com/banner.png", urls)
        self.assertNotIn("https://img.example.com/only-img.png", urls)
        self.assertIn("https://example.com/html?utm_source=google&utm_medium=cpc&utm_campaign=q2", urls)
        self.assertIn("https://en.wikipedia.org/wiki/Foo_(bar)", urls)
        self.assertIn("https://en.wikipedia.org/wiki/Baz_(qux)", urls)
        self.assertIn("https://example.com/wrapped?utm_source=a", urls)
        self.assertFalse(any("javascript:" in u.lower() for u in urls))

    def test_csv_tsv_delimiter_final_url_and_uppercase_header_casing(self) -> None:
        tsv = "base_url\tUTM_SOURCE\tutm_medium\tutm_campaign\nhttps://example.com\tgoogle\tcpc\tq2\n"
        items_tsv = extract_from_csv(tsv, "sheet.tsv")
        self.assertEqual(len(items_tsv), 1)
        self.assertIn("UTM_SOURCE=google", items_tsv[0].url)

        csv_both = (
            "base_url,utm_source,utm_medium,utm_campaign,final_url\n"
            "https://example.com,google,cpc,q2,https://example.com?utm_source=BAD&utm_medium=cpc&utm_campaign=q2\n"
        )
        items_both = extract_from_csv(csv_both, "both.csv")
        self.assertEqual(len(items_both), 2)
        self.assertTrue(any("utm_source=BAD" in i.url for i in items_both))

    def test_stdin_format_detection_bom_markdown_comma_and_html_fragments(self) -> None:
        from utm_taxonomy_lint.extractor import _detect_stdin_format

        self.assertEqual(_detect_stdin_format("See [link, here](https://example.com)"), "markdown")
        self.assertEqual(_detect_stdin_format('\ufeff<p><a href="https://example.com">hi</a></p>'), "html")
        self.assertEqual(_detect_stdin_format("<table><tr><td><a href='https://example.com'>x</a></td></tr></table>"), "html")
        self.assertEqual(_detect_stdin_format("<!-- nav --><a href='https://example.com'>x</a>"), "html")
        self.assertEqual(_detect_stdin_format("\ufeffurl,utm_source\nhttps://example.com,google"), "csv")
        self.assertEqual(_detect_stdin_format("base_url\tutm_source\nhttps://example.com\tgoogle"), "csv")

    def test_ut006_scans_fragment_and_path(self) -> None:
        cfg = TaxonomyConfig()
        item = ExtractedURL(
            "https://example.com/user/alice@example.com#token=secret123&phone=555-123-4567",
            "t",
            "1",
        )
        _, findings, _ = validate_url(item, cfg)
        ut006 = [f for f in findings if f.rule_id == "UT006"]
        self.assertEqual(len(ut006), 3)  # path email, fragment token, fragment phone

        item_ssn = ExtractedURL("https://example.com/page#123-45-6789", "t", "2")
        _, fs_ssn, _ = validate_url(item_ssn, cfg)
        self.assertTrue(any(f.rule_id == "UT006" and "ssn" in f.message.lower() for f in fs_ssn))

    def test_ut003_key_case_whitespace_and_ut004_fullmatch(self) -> None:
        cfg_no7 = TaxonomyConfig(ignore_rules=["UT007"])
        _, fs_key, _ = validate_url(
            ExtractedURL("https://example.com/?UTM_SOURCE=google&utm_medium=cpc&utm_campaign=q2", "t", "1"),
            cfg_no7,
        )
        self.assertTrue(any(f.rule_id == "UT003" and f.param == "UTM_SOURCE" for f in fs_key))

        cfg = TaxonomyConfig(allowed_sources=["google"], allowed_mediums=["cpc"])
        # %2B literal plus must NOT be flagged when another param has %20
        _, fs_plus, _ = validate_url(
            ExtractedURL("https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=a%2Bb&utm_content=c%20d", "t", "1"),
            cfg,
        )
        ws_params = {f.param for f in fs_plus if f.rule_id == "UT003" and "whitespace" in f.message.lower()}
        self.assertEqual(ws_params, {"utm_content"})

        # %09 / %0A / %0D must be caught
        for enc in ("%09", "%0A", "%0D"):
            _, fs_ws, _ = validate_url(
                ExtractedURL(f"https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=a{enc}b", "t", "1"),
                cfg,
            )
            self.assertTrue(any(f.rule_id == "UT003" and "whitespace" in f.message.lower() for f in fs_ws), enc)

        # Whitespace-only required param %20 triggers UT001 too
        _, fs_blank, _ = validate_url(
            ExtractedURL("https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=%20", "t", "1"),
            cfg,
        )
        self.assertTrue(any(f.rule_id == "UT001" for f in fs_blank))

        # Trailing newline fails fullmatch in UT004
        _, fs_nl, _ = validate_url(
            ExtractedURL("https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=q2%0A", "t", "1"),
            cfg,
        )
        self.assertTrue(any(f.rule_id == "UT004" for f in fs_nl))

    def test_ut005_subdomain_and_scheme_normalized_host(self) -> None:
        cfg = TaxonomyConfig(owned_domains=["https://www.example.com:8443/"])
        item = ExtractedURL(
            "https://blog.example.com/post?utm_source=google&utm_medium=cpc&utm_campaign=q2",
            "t",
            "1",
            source_domain="https://www.example.com:8443/",
        )
        _, findings, _ = validate_url(item, cfg)
        self.assertTrue(any(f.rule_id == "UT005" for f in findings))

        # Unrelated lookalike domain must NOT match
        item_ext = ExtractedURL(
            "https://notexample.com/post?utm_source=google&utm_medium=cpc&utm_campaign=q2",
            "t",
            "2",
            source_domain="https://example.com/",
        )
        _, fs_ext, _ = validate_url(item_ext, cfg)
        self.assertFalse(any(f.rule_id == "UT005" for f in fs_ext))

    def test_ut008_fragment_doc_anchor_allowed(self) -> None:
        cfg = TaxonomyConfig()
        _, fs_doc, _ = validate_url(ExtractedURL("https://example.com/docs#utm_source", "t", "1"), cfg)
        self.assertFalse(any(f.rule_id == "UT008" for f in fs_doc))
        _, fs_bad, _ = validate_url(ExtractedURL("https://example.com/docs#utm_source=google", "t", "2"), cfg)
        self.assertTrue(any(f.rule_id == "UT008" for f in fs_bad))

    def test_known_utm_keys_lowercase_comparison(self) -> None:
        cfg = TaxonomyConfig(optional_params=["UTM_Custom"])
        _, fs, _ = validate_url(
            ExtractedURL("https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=q2&utm_custom=abc", "t", "1"),
            cfg,
        )
        self.assertFalse(any(f.rule_id == "UT007" for f in fs))

    def test_lint_urls_scaled_score_leakage_and_zero_urls(self) -> None:
        cfg = TaxonomyConfig(allowed_sources=["google"], allowed_mediums=["cpc"])
        # 0 URLs
        rep0 = lint_urls(["empty.md"], [], cfg)
        self.assertEqual(rep0.urls_checked, 0)
        self.assertEqual(rep0.leakage_pct, 0.0)
        self.assertEqual(rep0.score, 100)
        from utm_taxonomy_lint.formatters import format_markdown, format_text
        self.assertIn("No URLs found", format_text(rep0))
        self.assertIn("No URLs found", format_markdown(rep0))

        # 100 URLs, 10 bad -> scaled score (90, not 0)
        items_100 = [
            ExtractedURL(f"https://example.com/{i}?utm_source=google&utm_medium=cpc&utm_campaign=q2-{i}", "s", str(i))
            for i in range(90)
        ] + [
            ExtractedURL(f"https://example.com/bad/{i}?utm_source=BAD&utm_medium=cpc&utm_campaign=q2-{i}", "s", str(i))
            for i in range(10)
        ]
        rep100 = lint_urls(["s"], items_100, cfg)
        self.assertEqual(rep100.score, 90)
        self.assertEqual(rep100.leakage_pct, 10.0)

        # Untracked URL with UT006 fails verdict & score, but does NOT inflate attribution leakage %
        rep_pii = lint_urls(
            ["s"],
            [
                ExtractedURL("https://example.com/a?utm_source=google&utm_medium=cpc&utm_campaign=q2", "s", "1"),
                ExtractedURL("https://example.com/reset?token=abc", "s", "2"),
            ],
            cfg,
        )
        self.assertEqual(rep_pii.verdict, "FAIL")
        self.assertEqual(rep_pii.leaking_urls, 0)
        self.assertEqual(rep_pii.leakage_pct, 0.0)
        self.assertLess(rep_pii.score, 100)

    def test_builder_inferred_medium_not_reslugified_and_scheme_restricted(self) -> None:
        cfg = TaxonomyConfig(
            allowed_sources=["newsletter"],
            allowed_mediums=["paid-email"],
            source_medium_pairs={"newsletter": ["paid-email"]},
            campaign_regex=r"^[a-z0-9]+(?:_[a-z0-9]+)*$",
            allow_unassigned_mediums=["paid-email"],
        )
        br = build_utm_url(
            "https://example.com",
            source="newsletter",
            campaign="q2 test",
            config=cfg,
            normalize=True,
            sep="_",
        )
        self.assertTrue(br.valid)
        self.assertIn("utm_medium=paid-email", br.url)
        self.assertIn("utm_campaign=q2_test", br.url)

        with self.assertRaises(ValueError):
            build_utm_url("javascript://example.com/x", source="google", medium="cpc", campaign="q2")

    def test_cli_channel_bare_qs_campaign_fallback_csv_build_and_warnings(self) -> None:
        buf_qs = io.StringIO()
        with redirect_stdout(buf_qs):
            rc = main(["channel", "utm_source=google&utm_medium=cpc"])
        self.assertEqual(rc, 0)
        self.assertIn("Paid Search", buf_qs.getvalue())

        buf_camp = io.StringIO()
        with redirect_stdout(buf_camp):
            rc_c = main(["channel", "https://example.com/?utm_source=google&utm_medium=cpc", "--campaign", "spring-shop"])
        self.assertEqual(rc_c, 0)
        self.assertIn("Paid Shopping", buf_camp.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            cfg_p = tmp_p / "taxonomy.json"
            cfg_p.write_text(
                json.dumps({
                    "allowed_sources": ["event", "google"],
                    "allowed_mediums": ["qr", "cpc"],
                    "source_medium_pairs": {"event": ["qr"], "google": ["cpc"]},
                }),
                encoding="utf-8",
            )
            # Single build warns to stderr on UT009 while still exiting 0
            b_out, b_err = io.StringIO(), io.StringIO()
            with redirect_stdout(b_out), redirect_stderr(b_err):
                rc_w = main(["build", "--url", "https://example.com", "--source", "event", "--medium", "qr", "--campaign", "q2-booth", "--config", str(cfg_p)])
            self.assertEqual(rc_w, 0)
            self.assertIn("UT009", b_err.getvalue())

            # CSV build: does NOT hijack generic 'id' column; handles bad row without aborting batch
            csv_p = tmp_p / "plan.csv"
            csv_p.write_text(
                "id,url,utm_source,utm_medium,utm_campaign\n"
                "row-1,https://example.com/ok,google,cpc,q2-ok\n"
                "row-2,javascript:alert(1),google,cpc,q2-bad\n",
                encoding="utf-8",
            )
            c_out, c_err = io.StringIO(), io.StringIO()
            with redirect_stdout(c_out), redirect_stderr(c_err):
                rc_csv = main(["build", "--csv", str(csv_p), "--config", str(cfg_p)])
            self.assertEqual(rc_csv, 1)
            self.assertNotIn("utm_id=row-1", c_out.getvalue())
            self.assertIn("true", c_out.getvalue())
            self.assertIn("false", c_out.getvalue())

            # Invalid regex in taxonomy.json exits 2 cleanly (no traceback)
            bad_cfg = tmp_p / "bad.json"
            bad_cfg.write_text(json.dumps({"campaign_regex": "[unclosed"}), encoding="utf-8")
            r_err = io.StringIO()
            with redirect_stderr(r_err):
                rc_re = main(["lint", "https://example.com/?utm_source=google&utm_medium=cpc&utm_campaign=q2", "--config", str(bad_cfg)])
            self.assertEqual(rc_re, 2)
            self.assertIn("Error:", r_err.getvalue())

    def test_markdown_formatter_escapes_all_table_cells(self) -> None:
        from utm_taxonomy_lint.formatters import format_markdown
        from utm_taxonomy_lint.models import Finding, LintReport

        rep = LintReport(
            sources=["a|b.md"],
            urls_checked=1,
            tracked_urls=1,
            leaking_urls=1,
            leakage_pct=100.0,
            score=0,
            verdict="FAIL",
            channel_breakdown={"Chan|Name": 1},
            findings=[
                Finding(
                    rule_id="UT002",
                    severity="ERROR",
                    category="Test",
                    source="a|b.md",
                    location="line|1",
                    url="https://example.com",
                    message="bad|msg\nline2",
                    recommendation="fix|rec",
                    param="p|1",
                    ga4_channel="Chan|Name",
                )
            ],
        )
        md = format_markdown(rep)
        self.assertIn("a\\|b.md", md)
        self.assertIn("line\\|1", md)
        self.assertIn("Chan\\|Name", md)
        self.assertIn("`p\\|1`", md)
        self.assertIn("bad\\|msg line2", md)
        self.assertIn("fix\\|rec", md)


if __name__ == "__main__":
    unittest.main()
