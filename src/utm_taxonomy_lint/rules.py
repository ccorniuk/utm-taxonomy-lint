"""Deterministic UTM taxonomy, internal-link, PII-in-URL, and GA4 channel validation rules."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from urllib.parse import parse_qsl, unquote, unquote_plus, urlsplit

from .ga4 import classify_ga4_channel
from .models import ExtractedURL, Finding, LintReport, TaxonomyConfig

EMAIL_PII_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_PII_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
SSN_PII_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
FRAGMENT_UTM_RE = re.compile(r"(?:^|[?&#;])utm_[a-z0-9_]*=", re.IGNORECASE)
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
    raw = netloc.strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        host = urlsplit(raw).hostname or ""
    else:
        host = urlsplit(f"//{raw}").hostname or ""
    host = host.rstrip(".")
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


def _scan_pii_value(
    item: ExtractedURL,
    raw_url: str,
    decoded_v: str,
    location_desc: str,
    *,
    param: str | None = None,
) -> list[Finding]:
    hits: list[Finding] = []
    if EMAIL_PII_RE.search(decoded_v):
        hits.append(
            Finding(
                rule_id="UT006",
                severity="ERROR",
                category="Privacy & Security",
                source=item.source,
                location=item.location,
                url=raw_url,
                param=param,
                message=f"Email address detected inside {location_desc}.",
                recommendation="Strip email addresses from URLs to comply with GA4 and privacy policies.",
            )
        )
    elif SSN_PII_RE.search(decoded_v):
        hits.append(
            Finding(
                rule_id="UT006",
                severity="ERROR",
                category="Privacy & Security",
                source=item.source,
                location=item.location,
                url=raw_url,
                param=param,
                message=f"SSN-like pattern detected inside {location_desc}.",
                recommendation="Remove sensitive identifiers from URLs immediately.",
            )
        )
    elif PHONE_PII_RE.search(decoded_v):
        hits.append(
            Finding(
                rule_id="UT006",
                severity="ERROR",
                category="Privacy & Security",
                source=item.source,
                location=item.location,
                url=raw_url,
                param=param,
                message=f"Phone number pattern detected inside {location_desc}.",
                recommendation="Remove phone numbers from URLs to prevent PII leakage into analytics.",
            )
        )
    return hits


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
    fragment_has_utm = bool(FRAGMENT_UTM_RE.search(parts.fragment))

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

    # UT006: PII-in-URL checks (run on ALL URLs, tracked or not: query, path, fragment)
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
            else:
                findings.extend(
                    _scan_pii_value(item, raw_url, decoded_v, f"query parameter '{k}'", param=k)
                )

        if parts.path:
            decoded_path = unquote(parts.path)
            findings.extend(_scan_pii_value(item, raw_url, decoded_path, "URL path"))

        if parts.fragment:
            frag_found = False
            if "=" in parts.fragment:
                frag_query = parts.fragment.split("?", 1)[1] if "?" in parts.fragment else parts.fragment
                for k, v in parse_qsl(frag_query, keep_blank_values=True):
                    kl = k.lower()
                    decoded_v = unquote_plus(v)
                    if kl in SENSITIVE_PARAM_KEYS and decoded_v:
                        frag_found = True
                        findings.append(
                            Finding(
                                rule_id="UT006",
                                severity="ERROR",
                                category="Privacy & Security",
                                source=item.source,
                                location=item.location,
                                url=raw_url,
                                param=k,
                                message=f"Sensitive PII/credential parameter '{k}' detected in URL fragment.",
                                recommendation="Remove PII and credentials from URL fragments.",
                            )
                        )
                    else:
                        frag_hits = _scan_pii_value(
                            item, raw_url, decoded_v, f"URL fragment parameter '{k}'", param=k
                        )
                        if frag_hits:
                            frag_found = True
                            findings.extend(frag_hits)
            if not frag_found:
                findings.extend(
                    _scan_pii_value(item, raw_url, unquote_plus(parts.fragment), "URL fragment")
                )

    # UT005: Internal-UTM detection
    source_host = _normalize_host(item.source_domain) if item.source_domain else ""
    same_site = bool(source_host) and bool(host) and (host == source_host or host.endswith(f".{source_host}"))
    is_internal = item.context == "internal" or is_relative or same_site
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
                        message="Internal link carries UTM parameters, which overwrites campaign attribution for subsequent events/conversions and pollutes GA4 campaign reports (without starting a new GA4 session).",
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

    # Build lowercase map of first non-empty (non-whitespace) UTM values
    utm_map: dict[str, str] = {}
    for k, v in utm_pairs:
        kl = k.lower()
        if kl not in utm_map and v.strip() != "":
            utm_map[kl] = v

    ga4_result = classify_ga4_channel(
        utm_map.get("utm_source", ""),
        utm_map.get("utm_medium", ""),
        utm_map.get("utm_campaign", ""),
    )
    predicted_channel = ga4_result.channel

    # UT007: Duplicate, empty, typo, or unknown utm_* keys
    known_utm_keys = (
        {k.lower() for k in config.required_params}
        | {k.lower() for k in config.optional_params}
        | STANDARD_UTM_KEYS
    )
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

    # UT003: Lowercase (keys and values) & whitespace checks
    if "UT003" not in ignored:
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
            if config.disallow_spaces and any(ch.isspace() for ch in v):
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
            if not re.fullmatch(config.campaign_regex, camp):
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
            if val and not re.fullmatch(pattern, val):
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
    error_url_count = 0
    warn_only_url_count = 0
    untracked_with_findings = 0
    channel_counts: Counter[str] = Counter()

    for item in items:
        is_tracked, item_findings, channel = validate_url(item, config, require_utm=require_utm)
        if is_tracked:
            tracked_count += 1
            if channel:
                channel_counts[channel] += 1
        elif item_findings:
            untracked_with_findings += 1

        has_error = any(f.severity == "ERROR" for f in item_findings)
        has_warning = any(f.severity == "WARNING" for f in item_findings)
        if has_error:
            error_url_count += 1
        elif has_warning:
            warn_only_url_count += 1

        # Exclude UT006 PII findings on untracked URLs from attribution leakage %.
        has_attr_leak = any(
            (f.severity == "ERROR" and (is_tracked or f.rule_id != "UT006"))
            or f.rule_id == "UT009"
            for f in item_findings
        )
        if is_tracked or has_attr_leak:
            evaluated_count += 1
            if has_attr_leak:
                leaking_count += 1
        all_findings.extend(item_findings)

    errors = sum(1 for f in all_findings if f.severity == "ERROR")
    warnings = sum(1 for f in all_findings if f.severity == "WARNING")

    leakage_pct = (leaking_count / evaluated_count) * 100.0 if evaluated_count > 0 else 0.0

    score_denom = tracked_count + untracked_with_findings
    if len(items) == 0 or score_denom == 0:
        score = 100
    else:
        error_rate = error_url_count / score_denom
        warn_rate = warn_only_url_count / score_denom
        penalty = round(error_rate * 100 + warn_rate * 35)
        score = max(0, min(100, 100 - penalty))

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
