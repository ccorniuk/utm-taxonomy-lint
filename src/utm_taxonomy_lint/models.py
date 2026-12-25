"""Data models and taxonomy.json contract for utm-taxonomy-lint."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


RULE_CATALOG: dict[str, dict[str, str]] = {
    "UT001": {
        "severity": "ERR",
        "category": "Completeness",
        "summary": "Missing required UTM parameters (default: utm_source, utm_medium, utm_campaign).",
    },
    "UT002": {
        "severity": "ERR",
        "category": "Taxonomy Contract",
        "summary": "Disallowed utm_source, utm_medium, or invalid source/medium pairing vs. taxonomy.json.",
    },
    "UT003": {
        "severity": "ERR",
        "category": "Formatting",
        "summary": "Uppercase characters (when enforce_lowercase is enabled) or unescaped/encoded spaces in UTM values.",
    },
    "UT004": {
        "severity": "ERR",
        "category": "Naming Convention",
        "summary": "utm_campaign or parameter value fails configured regex pattern or exceeds max length.",
    },
    "UT005": {
        "severity": "ERR",
        "category": "Attribution Integrity",
        "summary": "Internal-UTM detection: UTM parameters on internal links overwrite campaign attribution for subsequent events/conversions and pollute GA4 campaign reports (without starting a new GA4 session).",
    },
    "UT006": {
        "severity": "ERR",
        "category": "Privacy & Security",
        "summary": "PII in URL query string or fragment (emails, phone numbers, SSNs, or sensitive parameter keys).",
    },
    "UT007": {
        "severity": "WARN",
        "category": "Parameter Hygiene",
        "summary": "Duplicate UTM keys, empty UTM values, misspelled utm_* keys, or unknown utm_* parameters.",
    },
    "UT008": {
        "severity": "WARN",
        "category": "URL Structure",
        "summary": "Non-HTTPS campaign links, malformed double '?' query strings, or '#fragment' placed before '?utm_...'.",
    },
    "UT009": {
        "severity": "WARN",
        "category": "GA4 Attribution",
        "summary": "GA4 Default Channel Grouping classifies this source/medium pair as 'Unassigned' (attribution leakage).",
    },
}


DEFAULT_ALLOWED_SOURCES = [
    "google",
    "linkedin",
    "facebook",
    "instagram",
    "youtube",
    "x",
    "tiktok",
    "reddit",
    "newsletter",
    "email",
    "partner",
    "webinar",
    "event",
    "direct-mail",
]

DEFAULT_ALLOWED_MEDIUMS = [
    "cpc",
    "paid-social",
    "organic-social",
    "email",
    "display",
    "video",
    "referral",
    "partner",
    "event",
    "qr",
    "ai-assistant",
]

DEFAULT_SOURCE_MEDIUM_PAIRS: dict[str, list[str]] = {
    "google": ["cpc", "display", "video"],
    "linkedin": ["paid-social", "organic-social"],
    "facebook": ["paid-social", "organic-social"],
    "instagram": ["paid-social", "organic-social"],
    "youtube": ["video", "organic-social", "paid-social"],
    "newsletter": ["email"],
    "email": ["email"],
}


@dataclass
class TaxonomyConfig:
    """Single-source-of-truth UTM taxonomy contract."""

    allowed_sources: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_SOURCES))
    allowed_mediums: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_MEDIUMS))
    source_medium_pairs: dict[str, list[str]] = field(default_factory=dict)
    required_params: list[str] = field(
        default_factory=lambda: ["utm_source", "utm_medium", "utm_campaign"]
    )
    optional_params: list[str] = field(
        default_factory=lambda: ["utm_content", "utm_term", "utm_id"]
    )
    enforce_lowercase: bool = True
    disallow_spaces: bool = True
    campaign_regex: str = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    param_regex: dict[str, str] = field(default_factory=dict)
    max_param_length: int = 100
    owned_domains: list[str] = field(default_factory=list)
    flag_pii: bool = True
    allow_unknown_utm_params: bool = False
    require_https: bool = True
    warn_ga4_unassigned: bool = True
    allow_unassigned_mediums: list[str] = field(default_factory=list)
    ignore_rules: list[str] = field(default_factory=list)

    @classmethod
    def from_file(cls, path: Path) -> "TaxonomyConfig":
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError(f"taxonomy.json must contain a JSON object: {path}")
        valid_fields = set(cls.__dataclass_fields__.keys())
        kwargs: dict[str, Any] = {}
        for key, value in raw.items():
            if key in valid_fields:
                kwargs[key] = value
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_sources": self.allowed_sources,
            "allowed_mediums": self.allowed_mediums,
            "source_medium_pairs": self.source_medium_pairs,
            "required_params": self.required_params,
            "optional_params": self.optional_params,
            "enforce_lowercase": self.enforce_lowercase,
            "disallow_spaces": self.disallow_spaces,
            "campaign_regex": self.campaign_regex,
            "param_regex": self.param_regex,
            "max_param_length": self.max_param_length,
            "owned_domains": self.owned_domains,
            "flag_pii": self.flag_pii,
            "allow_unknown_utm_params": self.allow_unknown_utm_params,
            "require_https": self.require_https,
            "warn_ga4_unassigned": self.warn_ga4_unassigned,
            "allow_unassigned_mediums": self.allow_unassigned_mediums,
            "ignore_rules": self.ignore_rules,
        }


@dataclass
class ExtractedURL:
    """A URL extracted from a CLI argument, CSV row, Markdown file, or HTML page."""

    url: str
    source: str
    location: str  # e.g. "line 14", "row 3 (destination_url)", "arg 1"
    context: str = "external"  # external | internal
    source_domain: str = ""


@dataclass
class Finding:
    """Single deterministic UTM lint violation."""

    rule_id: str
    severity: str  # ERROR | WARNING | INFO
    category: str
    source: str
    location: str
    url: str
    message: str
    recommendation: str
    param: str | None = None
    ga4_channel: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "category": self.category,
            "source": self.source,
            "location": self.location,
            "url": self.url,
            "param": self.param,
            "message": self.message,
            "recommendation": self.recommendation,
        }
        if self.ga4_channel is not None:
            payload["ga4_channel"] = self.ga4_channel
        return payload


@dataclass
class LintReport:
    """Aggregated UTM lint report across one or more inputs."""

    sources: list[str]
    urls_checked: int
    tracked_urls: int
    leaking_urls: int
    leakage_pct: float
    score: int
    verdict: str  # PASS | WARN | FAIL
    channel_breakdown: dict[str, int]
    findings: list[Finding]

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARNING")

    @property
    def info_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "INFO")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sources": self.sources,
            "urls_checked": self.urls_checked,
            "tracked_urls": self.tracked_urls,
            "leaking_urls": self.leaking_urls,
            "leakage_pct": round(self.leakage_pct, 1),
            "score": self.score,
            "verdict": self.verdict,
            "channel_breakdown": self.channel_breakdown,
            "summary": {
                "errors": self.error_count,
                "warnings": self.warning_count,
                "info": self.info_count,
            },
            "findings": [f.to_dict() for f in self.findings],
        }
