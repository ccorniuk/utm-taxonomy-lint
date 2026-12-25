"""Safe, taxonomy-enforced campaign URL builder (`utm build`)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import ExtractedURL, Finding, TaxonomyConfig
from .rules import validate_url


@dataclass
class BuildResult:
    """Result of building and validating a single campaign URL."""

    url: str
    valid: bool
    findings: list[Finding]
    ga4_channel: str | None = None
    inferred_medium: str | None = None


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _slugify_value(value: str, sep: str = "-") -> str:
    cleaned = _strip_accents(value).strip().lower()
    cleaned = re.sub(r"[\s_\-]+", sep, cleaned)
    cleaned = re.sub(r"[^a-z0-9" + re.escape(sep) + r"]+", "", cleaned)
    cleaned = re.sub(re.escape(sep) + r"{2,}", sep, cleaned)
    return cleaned.strip(sep)


def _infer_medium(source: str, config: TaxonomyConfig) -> str | None:
    if not source or not config.source_medium_pairs:
        return None
    pair_map = {k.lower(): v for k, v in config.source_medium_pairs.items()}
    allowed = pair_map.get(source.strip().lower())
    if allowed and len(allowed) == 1:
        return allowed[0]
    return None


def build_utm_url(
    base_url: str,
    *,
    source: str,
    medium: str | None = None,
    campaign: str = "",
    content: str | None = None,
    term: str | None = None,
    utm_id: str | None = None,
    config: TaxonomyConfig | None = None,
    normalize: bool = False,
    sep: str = "-",
) -> BuildResult:
    """Assemble a campaign URL and validate it against taxonomy.json before returning."""
    cfg = config or TaxonomyConfig()
    raw_base = base_url.strip()
    parts = urlsplit(raw_base)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        raise ValueError(
            f"Base URL must use http:// or https:// and include a host (e.g. https://example.com/page): {base_url}"
        )

    existing = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_")]

    def _prep(val: str | None) -> str | None:
        if val is None:
            return None
        return _slugify_value(val, sep=sep) if normalize else val.strip()

    prep_source = _prep(source) or ""
    inferred: str | None = None
    if medium is None or medium.strip() == "":
        inferred = _infer_medium(prep_source, cfg)
        # Preserve canonical medium from taxonomy.json without re-slugifying with --sep.
        prep_medium = inferred.strip() if inferred else ""
    else:
        prep_medium = _prep(medium) or ""

    utm_values: list[tuple[str, str]] = []
    for key, val in [
        ("utm_source", prep_source),
        ("utm_medium", prep_medium),
        ("utm_campaign", _prep(campaign)),
        ("utm_content", _prep(content)),
        ("utm_term", _prep(term)),
        ("utm_id", _prep(utm_id)),
    ]:
        if val is not None and val != "":
            utm_values.append((key, val))

    combined = existing + utm_values
    new_query = urlencode(combined)
    built_url = urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))

    item = ExtractedURL(url=built_url, source="<build>", location="utm build", context="external")
    _, findings, ga4_channel = validate_url(item, cfg, require_utm=True)
    has_errors = any(f.severity == "ERROR" for f in findings)
    return BuildResult(
        url=built_url,
        valid=not has_errors,
        findings=findings,
        ga4_channel=ga4_channel,
        inferred_medium=inferred,
    )
