"""Deterministic UTM taxonomy, internal-link, PII-in-URL, and GA4 channel validation rules."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from .ga4 import classify_ga4_channel
from .models import ExtractedURL, Finding, LintReport, TaxonomyConfig

EMAIL_PII_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_PII_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
SSN_PII_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
SENSITIVE_PARAM_KEYS = {
    "email",
    "e-mail",
    "user_email",
    "phone",
    "tel",
    "mobile",
    "ssn",
    "social_security",
    "first_name",
    "firstname",
    "last_name",
    "lastname",
    "full_name",
    "dob",
    "birthdate",
    "password",
    "passwd",
    "pwd",
    "token",
    "access_token",
    "api_key",
    "apikey",
    "secret",
}

STANDARD_UTM_KEYS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "utm_id",
    "utm_source_platform",
    "utm_creative_format",
    "utm_marketing_tactic",
}


def _normalize_host(netloc: str) -> str:
    host = netloc.strip().lower().split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def _domain_matches(host: str, owned_domains: list[str]) -> bool:
    if not host:
        return False
    for raw in owned_domains:
        dom = _normalize_host(raw)
        if not dom:
            continue
        if host == dom or host.endswith(f".{dom}"):
            return True
    return False


def validate_url(
    item: ExtractedURL,
    config: TaxonomyConfig,
    *,
    require_utm: bool = False,
) -> tuple[bool, list[Finding], str | None]:
    """Validate a single ExtractedURL against taxonomy.json and GA4 channel rules.

    Returns (is_tracked_url, findings, predicted_ga4_channel).
    """
    ignored = {r.upper() for r in config.ignore_rules}
    findings: list[Finding] = []
    raw_url = item.url.strip()

    parts = urlsplit(raw_url)
    host = _normalize_host(parts.netloc)
    is_relative = not parts.scheme and not parts.netloc

    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    utm_pairs = [(k, v) for k, v in query_pairs if k.lower().startswith("utm_")]
    has_utm = len(utm_pairs) > 0
    fragment_has_utm = "utm_" in parts.fragment.lower()

    # UT008: URL structure & protocol hygiene
    if "UT008" not in ignored:
        if fragment_has_utm:
            findings.append(
                Finding(
                    rule_id="UT008",
                    severity="ERROR",
                    category="URL Structure",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    message="UTM parameters appear after '#' fragment and will not be sent to analytics.",
                    recommendation="Move '?utm_...' parameters before the '#fragment' anchor.",
                )
            )
        if raw_url.count("?") > 1 and "?" in parts.query:
            findings.append(
                Finding(
                    rule_id="UT008",
                    severity="ERROR",
                    category="URL Structure",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    message="URL contains multiple '?' characters in the query string.",
                    recommendation="Replace secondary '?' characters with '&' so parameters parse cleanly.",
                )
            )
        if config.require_https and parts.scheme.lower() == "http" and (has_utm or require_utm):
            findings.append(
                Finding(
                    rule_id="UT008",
                    severity="WARNING",
                    category="URL Structure",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    message="Campaign URL uses insecure 'http://' instead of 'https://'.",
                    recommendation="Switch to 'https://' to avoid redirect stripping of UTM parameters.",
                )
            )

    # UT006: PII-in-URL checks (run on ALL URLs, tracked or not)
    if config.flag_pii and "UT006" not in ignored:
        for k, v in query_pairs:
            kl = k.lower()
            decoded_v = unquote_plus(v)
            if kl in SENSITIVE_PARAM_KEYS and decoded_v:
                findings.append(
                    Finding(
                        rule_id="UT006",
                        severity="ERROR",
                        category="Privacy & Security",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        message=f"Sensitive PII/credential query parameter '{k}' detected in URL.",
                        recommendation="Remove PII and credentials from URLs; pass opaque IDs or use server-side POST payloads.",
                    )
                )
            elif EMAIL_PII_RE.search(decoded_v):
                findings.append(
                    Finding(
                        rule_id="UT006",
                        severity="ERROR",
                        category="Privacy & Security",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        message=f"Email address detected inside query parameter '{k}'.",
                        recommendation="Strip email addresses from URLs to comply with GA4 and privacy policies.",
                    )
                )
            elif SSN_PII_RE.search(decoded_v):
                findings.append(
                    Finding(
                        rule_id="UT006",
                        severity="ERROR",
                        category="Privacy & Security",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        message=f"SSN-like pattern detected inside query parameter '{k}'.",
                        recommendation="Remove sensitive identifiers from URL parameters immediately.",
                    )
                )
            elif PHONE_PII_RE.search(decoded_v):
                findings.append(
                    Finding(
                        rule_id="UT006",
                        severity="ERROR",
                        category="Privacy & Security",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        message=f"Phone number pattern detected inside query parameter '{k}'.",
                        recommendation="Remove phone numbers from URL parameters to prevent PII leakage into analytics.",
                    )
                )
        if parts.fragment and EMAIL_PII_RE.search(unquote_plus(parts.fragment)):
            findings.append(
                Finding(
                    rule_id="UT006",
                    severity="ERROR",
                    category="Privacy & Security",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    message="Email address detected inside URL fragment.",
                    recommendation="Remove PII from URL fragments.",
                )
            )

    # UT005: Internal-UTM detection
    is_internal = (
        item.context == "internal"
        or is_relative
        or (
            bool(item.source_domain)
            and bool(host)
            and _normalize_host(item.source_domain) == host
        )
    )
    if has_utm and "UT005" not in ignored:
        if is_internal:
            if not config.owned_domains or is_relative or _domain_matches(host, config.owned_domains):
                findings.append(
                    Finding(
                        rule_id="UT005",
                        severity="ERROR",
                        category="Attribution Integrity",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        message="Internal link carries UTM parameters, which overwrites original acquisition source and breaks sessions.",
                        recommendation="Remove UTM parameters from internal site navigation/CTAs; use GA4 events or data attributes instead.",
                    )
                )

    if not has_utm:
        if require_utm and not is_internal and "UT001" not in ignored:
            if not config.owned_domains or _domain_matches(host, config.owned_domains):
                findings.append(
                    Finding(
                        rule_id="UT001",
                        severity="ERROR",
                        category="Completeness",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        message="Campaign/outbound URL is missing required UTM parameters.",
                        recommendation=f"Add {', '.join(config.required_params)} using `utm build`.",
                    )
                )
        return False, findings, None

    # Build lowercase map of first non-empty UTM values
    utm_map: dict[str, str] = {}
    for k, v in utm_pairs:
        kl = k.lower()
        if kl not in utm_map and v != "":
            utm_map[kl] = v

    ga4_result = classify_ga4_channel(
        utm_map.get("utm_source", ""),
        utm_map.get("utm_medium", ""),
        utm_map.get("utm_campaign", ""),
    )
    predicted_channel = ga4_result.channel

    # UT007: Duplicate, empty, typo, or unknown utm_* keys
    known_utm_keys = set(config.required_params) | set(config.optional_params) | STANDARD_UTM_KEYS
    key_counts = Counter(k.lower() for k, _ in utm_pairs)
    if "UT007" not in ignored:
        for k_lower, count in key_counts.items():
            if count > 1:
                findings.append(
                    Finding(
                        rule_id="UT007",
                        severity="ERROR",
                        category="Parameter Hygiene",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k_lower,
                        ga4_channel=predicted_channel,
                        message=f"Duplicate UTM parameter '{k_lower}' appears {count} times.",
                        recommendation=f"Keep a single '{k_lower}' parameter so analytics platforms do not pick unpredictable values.",
                    )
                )
        for k, v in utm_pairs:
            kl = k.lower()
            if k != kl and config.enforce_lowercase:
                findings.append(
                    Finding(
                        rule_id="UT003",
                        severity="ERROR",
                        category="Formatting",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"UTM parameter key '{k}' contains uppercase characters.",
                        recommendation=f"Rename parameter key to lowercase '{kl}'.",
                    )
                )
            if v.strip() == "":
                findings.append(
                    Finding(
                        rule_id="UT007",
                        severity="WARNING",
                        category="Parameter Hygiene",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"UTM parameter '{k}' has an empty value.",
                        recommendation=f"Populate '{k}' with a valid value or remove the empty parameter.",
                    )
                )
            if kl not in known_utm_keys and not config.allow_unknown_utm_params:
                close = difflib.get_close_matches(kl, sorted(known_utm_keys), n=1, cutoff=0.72)
                hint = f" Did you mean '{close[0]}'?" if close else ""
                findings.append(
                    Finding(
                        rule_id="UT007",
                        severity="WARNING",
                        category="Parameter Hygiene",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"Unknown UTM parameter '{k}'.{hint}",
                        recommendation="Use only parameters defined in taxonomy.json required_params/optional_params.",
                    )
                )

    # UT001: Required UTM parameters
    if "UT001" not in ignored:
        missing = [req for req in config.required_params if not utm_map.get(req.lower())]
        if missing:
            findings.append(
                Finding(
                    rule_id="UT001",
                    severity="ERROR",
                    category="Completeness",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    param=", ".join(missing),
                    ga4_channel=predicted_channel,
                    message=f"Missing required UTM parameter(s): {', '.join(missing)}.",
                    recommendation="Provide all required UTM parameters defined in taxonomy.json.",
                )
            )

    # UT003: Lowercase & space checks
    if "UT003" not in ignored:
        for k, v in utm_pairs:
            if not v:
                continue
            if config.enforce_lowercase and any(ch.isupper() for ch in v):
                findings.append(
                    Finding(
                        rule_id="UT003",
                        severity="ERROR",
                        category="Formatting",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"UTM value '{k}={v}' contains uppercase characters (splits GA4/CRM attribution).",
                        recommendation=f"Use lowercase '{v.lower()}' instead.",
                    )
                )
            if config.disallow_spaces and (" " in v or "%20" in raw_url and " " in unquote_plus(v)):
                hyphenated = re.sub(r"\s+", "-", v.strip().lower())
                findings.append(
                    Finding(
                        rule_id="UT003",
                        severity="ERROR",
                        category="Formatting",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"UTM value '{k}={v}' contains whitespace.",
                        recommendation=f"Replace spaces with hyphens: '{hyphenated}'.",
                    )
                )

    # UT002: Allowed sources, mediums, and source/medium pairs
    if "UT002" not in ignored:
        src = utm_map.get("utm_source", "")
        med = utm_map.get("utm_medium", "")
        allowed_src_lower = {s.lower() for s in config.allowed_sources}
        allowed_med_lower = {m.lower() for m in config.allowed_mediums}

        if src and config.allowed_sources and src.lower() not in allowed_src_lower:
            close = difflib.get_close_matches(src.lower(), sorted(allowed_src_lower), n=1, cutoff=0.6)
            hint = f" Closest allowed value: '{close[0]}'." if close else ""
            findings.append(
                Finding(
                    rule_id="UT002",
                    severity="ERROR",
                    category="Taxonomy Contract",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    param="utm_source",
                    ga4_channel=predicted_channel,
                    message=f"Disallowed utm_source '{src}'.{hint}",
                    recommendation=f"Use an approved source from taxonomy.json ({', '.join(config.allowed_sources[:6])}...).",
                )
            )
        if med and config.allowed_mediums and med.lower() not in allowed_med_lower:
            close = difflib.get_close_matches(med.lower(), sorted(allowed_med_lower), n=1, cutoff=0.6)
            hint = f" Closest allowed value: '{close[0]}'." if close else ""
            findings.append(
                Finding(
                    rule_id="UT002",
                    severity="ERROR",
                    category="Taxonomy Contract",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    param="utm_medium",
                    ga4_channel=predicted_channel,
                    message=f"Disallowed utm_medium '{med}'.{hint}",
                    recommendation=f"Use an approved medium from taxonomy.json ({', '.join(config.allowed_mediums[:6])}...).",
                )
            )
        if src and med and config.source_medium_pairs:
            pair_map = {k.lower(): [m.lower() for m in v] for k, v in config.source_medium_pairs.items()}
            allowed_for_src = pair_map.get(src.lower())
            if allowed_for_src is not None and med.lower() not in allowed_for_src:
                findings.append(
                    Finding(
                        rule_id="UT002",
                        severity="ERROR",
                        category="Taxonomy Contract",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param="utm_medium",
                        ga4_channel=predicted_channel,
                        message=f"Invalid source/medium pair '{src}/{med}'.",
                        recommendation=f"For utm_source='{src}', taxonomy.json allows utm_medium: {', '.join(allowed_for_src)}.",
                    )
                )

    # UT004: Regex and max length checks
    if "UT004" not in ignored:
        camp = utm_map.get("utm_campaign", "")
        if camp and config.campaign_regex:
            if not re.match(config.campaign_regex, camp):
                findings.append(
                    Finding(
                        rule_id="UT004",
                        severity="ERROR",
                        category="Naming Convention",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param="utm_campaign",
                        ga4_channel=predicted_channel,
                        message=f"utm_campaign '{camp}' does not match required pattern '{config.campaign_regex}'.",
                        recommendation="Format utm_campaign using lowercase letters, numbers, and hyphens per taxonomy.json.",
                    )
                )
        for param_name, pattern in config.param_regex.items():
            val = utm_map.get(param_name.lower(), "")
            if val and not re.match(pattern, val):
                findings.append(
                    Finding(
                        rule_id="UT004",
                        severity="ERROR",
                        category="Naming Convention",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=param_name,
                        ga4_channel=predicted_channel,
                        message=f"{param_name} '{val}' does not match required pattern '{pattern}'.",
                        recommendation=f"Update {param_name} to match taxonomy.json pattern '{pattern}'.",
                    )
                )
        for k, v in utm_pairs:
            if len(v) > config.max_param_length:
                findings.append(
                    Finding(
                        rule_id="UT004",
                        severity="WARNING",
                        category="Naming Convention",
                        source=item.source,
                        location=item.location,
                        url=raw_url,
                        param=k,
                        ga4_channel=predicted_channel,
                        message=f"{k} exceeds max length ({len(v)} > {config.max_param_length} chars).",
                        recommendation=f"Shorten {k} to {config.max_param_length} characters or fewer.",
                    )
                )

    # UT009: GA4 Default Channel Grouping Unassigned risk
    if config.warn_ga4_unassigned and "UT009" not in ignored:
        med_lower = utm_map.get("utm_medium", "").lower()
        allowed_unassigned = {m.lower() for m in config.allow_unassigned_mediums}
        if predicted_channel == "Unassigned" and med_lower and med_lower not in allowed_unassigned:
            findings.append(
                Finding(
                    rule_id="UT009",
                    severity="WARNING",
                    category="GA4 Attribution",
                    source=item.source,
                    location=item.location,
                    url=raw_url,
                    param="utm_medium",
                    ga4_channel=predicted_channel,
                    message=f"GA4 will file '{utm_map.get('utm_source', '')} / {med_lower}' under 'Unassigned'.",
                    recommendation="Use a GA4-recognized medium (cpc, paid-social, social, email, display, referral, affiliate, sms) or whitelist it in allow_unassigned_mediums.",
                )
            )

    # Attach predicted GA4 channel to earlier UT005/UT006/UT008 findings on this tracked URL
    for f in findings:
        if f.ga4_channel is None:
            f.ga4_channel = predicted_channel

    return True, findings, predicted_channel


def lint_urls(
    sources: list[str],
    items: list[ExtractedURL],
    config: TaxonomyConfig,
    *,
    require_utm: bool = False,
) -> LintReport:
    """Validate a collection of ExtractedURLs and compute Compliance Score + Attribution Leakage %."""
    all_findings: list[Finding] = []
    tracked_count = 0
    evaluated_count = 0
    leaking_count = 0
    channel_counts: Counter[str] = Counter()

    for item in items:
        is_tracked, item_findings, channel = validate_url(item, config, require_utm=require_utm)
        if is_tracked:
            tracked_count += 1
            if channel:
                channel_counts[channel] += 1
        has_leak = any(f.severity == "ERROR" or f.rule_id == "UT009" for f in item_findings)
        if is_tracked or has_leak:
            evaluated_count += 1
            if has_leak:
                leaking_count += 1
        all_findings.extend(item_findings)

    errors = sum(1 for f in all_findings if f.severity == "ERROR")
    warnings = sum(1 for f in all_findings if f.severity == "WARNING")

    leakage_pct = (leaking_count / evaluated_count) * 100.0 if evaluated_count > 0 else 0.0

    if len(items) == 0:
        score = 100
    else:
        penalty = errors * 12 + warnings * 4
        score = max(0, 100 - penalty)

    if errors > 0:
        verdict = "FAIL"
    elif warnings > 0:
        verdict = "WARN"
    else:
        verdict = "PASS"

    return LintReport(
        sources=sources,
        urls_checked=len(items),
        tracked_urls=tracked_count,
        leaking_urls=leaking_count,
        leakage_pct=leakage_pct,
        score=score,
        verdict=verdict,
        channel_breakdown=dict(channel_counts.most_common()),
        findings=all_findings,
    )
