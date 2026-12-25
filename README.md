# utm-taxonomy-lint

**A zero-dependency campaign URL, CSV, Markdown, and HTML UTM validator, GA4 channel predictor, and safe `utm build` CLI driven by a single `taxonomy.json` contract.**

No fragile UTM spreadsheets. No external Python packages. Catches casing drift, GA4 `Unassigned` attribution leakage, internal-UTM attribution overwrites, and PII-in-URL leaks before campaigns go live.

---

## See It Work

Three commands around one `taxonomy.json` contract:

```text
# 1. Predict where GA4 Default Channel Grouping will file a link before launch
$ utm channel linkedin paid-social
Paid Social  (GA4 social source 'linkedin' with paid medium 'paid-social'.)

$ utm channel event qr
Unassigned  (GA4 has no default channel rule matching 'event / qr'.)

# 2. Build a validated link (auto-infers medium when unambiguous, strips accents, preserves #anchors)
$ utm build --url "https://example.com/demo#pricing" --source Newsletter --campaign "Promoção Q2 2026" --normalize --verbose --config taxonomy.json.example
Note: inferred utm_medium='email' from taxonomy.json source_medium_pairs.
GA4 Channel: Email
https://example.com/demo?utm_source=newsletter&utm_medium=email&utm_campaign=promocao-q2-2026#pricing

# 3. Refuse any link that breaks your taxonomy contract
$ utm build --url "https://example.com/demo" --source linkedin --medium cpc --campaign 2026-q2-launch --config taxonomy.json.example
Refused to build URL — taxonomy.json validation failed:
[ERR ] UT002: Invalid source/medium pair 'linkedin/cpc'.
       -> For utm_source='linkedin', taxonomy.json allows utm_medium: paid-social, organic-social.
```

---

## Why This Exists

Attribution rots silently across teams and agencies: one person tags `utm_source=LinkedIn`, another writes `linkedin`, an agency pairs `linkedin` with `cpc` instead of `paid-social`, an offline QR code lands in GA4 `Unassigned`, a landing page puts UTMs on an internal CTA button and overwrites the original traffic source, or an email template appends `email=alex@acme.io` to a tracked link.

`utm-taxonomy-lint` enforces one version-controlled `taxonomy.json` contract across Marketing Ops, Demand Gen, and RevOps workflows:

- **Controlled vocabulary and source/medium pairs (`UT001`, `UT002`):** Validates required parameters (`utm_source`, `utm_medium`, `utm_campaign`), approved source and medium allowlists, and valid `source/medium` combinations.
- **Lowercase and naming regex enforcement (`UT003`, `UT004`):** Flags uppercase characters, spaces, max-length violations, and `utm_campaign` strings that fail your naming regex.
- **GA4 Default Channel Grouping predictor and `Unassigned` catch (`UT009` + `utm channel`):** Classifies every tracked link against GA4's published channel rules, flags `Unassigned` traffic before launch (with an `allow_unassigned_mediums` escape hatch), and reports an **Attribution Leakage %** score.
- **Internal-UTM attribution overwrite detection (`UT005`):** Scans HTML pages, Markdown docs, and same-domain links (`--context internal` / `--source-domain`) to catch internal UTMs before they overwrite campaign attribution for subsequent events/conversions and pollute GA4 campaign reports (in GA4, campaign changes do not start a new session).
- **PII-in-URL firewall (`UT006`):** Detects email addresses, phone numbers, SSNs, and sensitive query keys (`email=`, `phone=`, `token=`, `password=`) anywhere in URLs or fragments.
- **Parameter and URL structure hygiene (`UT007`, `UT008`):** Flags duplicate UTM keys, empty values, typos (`utm_soruce` with fuzzy fix suggestions), `http://` links, double `?` separators, and `#fragment?utm_...` ordering bugs.
- **Safe `utm build` generator:** Builds single or batch CSV links with optional `--normalize` (lowercase, Unicode accent stripping, `-` or `_` separator via `--sep`) and unambiguous `--medium` inference, refusing to emit invalid links.

---

## Installation

Requires **Python 3.10+** (zero third-party dependencies). Installs both `utm-taxonomy-lint` and the short `utm` command.

```bash
pip install git+https://github.com/ccorniuk/utm-taxonomy-lint.git
```

> **Windows tip:** If your Python `Scripts` folder is not on `PATH`, run `python -m utm_taxonomy_lint` instead of `utm`.

---

## Quickstart

```bash
# Generate a starter taxonomy.json contract
utm init

# Lint a campaign CSV, Markdown folder, HTML page, or raw URL
utm lint examples/campaigns_sample.csv --config taxonomy.json.example
utm lint examples/internal_nav_sample.html --config taxonomy.json.example --context internal
utm lint content/ --config taxonomy.json.example --format markdown --output utm-audit.md

# Pipe URLs or CSVs over stdin (non-TTY friendly)
cat examples/campaigns_sample.csv | utm lint - --config taxonomy.json.example --format json

# Predict GA4 channel grouping (exit 1 if Unassigned)
utm channel event qr --fail-unassigned

# Batch-build validated URLs from a campaign CSV
utm build --csv campaign-plan.csv --normalize --config taxonomy.json.example --output built-urls.csv

# List all built-in rules
utm --list-rules
```

---

## Example Lint Output

```text
utm-taxonomy-lint report
====================================================================
Sources         : examples/campaigns_sample.csv
URLs Inspected  : 5 total (4 with UTM params)
Verdict         : FAIL  |  Compliance Score: 33/100  |  Attribution Leakage: 80% (4 leaking)
GA4 Channels    : Paid Social: 2, Unassigned: 1, Email: 1
--------------------------------------------------------------------
[ERR ] UT003 [utm_source] (examples/campaigns_sample.csv row 3 (destination_url) -> GA4: Paid Social): UTM value 'utm_source=LinkedIn' contains uppercase characters (splits GA4/CRM attribution).
       URL: https://example.com/demo?utm_source=LinkedIn&utm_medium=cpc&utm_campaign=Spring Launch 2026
       -> Use lowercase 'linkedin' instead.
[ERR ] UT002 [utm_medium] (examples/campaigns_sample.csv row 3 (destination_url) -> GA4: Paid Social): Invalid source/medium pair 'LinkedIn/cpc'.
       URL: https://example.com/demo?utm_source=LinkedIn&utm_medium=cpc&utm_campaign=Spring Launch 2026
       -> For utm_source='LinkedIn', taxonomy.json allows utm_medium: paid-social, organic-social.
[WARN] UT009 [utm_medium] (examples/campaigns_sample.csv row 4 (destination_url) -> GA4: Unassigned): GA4 will file 'event / qr' under 'Unassigned'.
       URL: https://example.com/booth?utm_source=event&utm_medium=qr&utm_campaign=2026-q2-summit-booth
       -> Use a GA4-recognized medium (cpc, paid-social, social, email, display, referral, affiliate, sms) or whitelist it in allow_unassigned_mediums.
[ERR ] UT006 [email] (examples/campaigns_sample.csv row 5 (destination_url) -> GA4: Email): Sensitive PII/credential query parameter 'email' detected in URL.
       URL: https://example.com/pricing?utm_source=newsletter&utm_medium=email&utm_campaign=2026-q2-digest&email=alex@acme.io
       -> Remove PII and credentials from URLs; pass opaque IDs or use server-side POST payloads.
[ERR ] UT008 (examples/campaigns_sample.csv row 6 (destination_url)): UTM parameters appear after '#' fragment and will not be sent to analytics.
       URL: https://example.com/guide#cta?utm_source=google&utm_medium=cpc&utm_campaign=2026-q2-search
       -> Move '?utm_...' parameters before the '#fragment' anchor.
--------------------------------------------------------------------
Summary: 7 error(s), 1 warning(s), 0 info
```

---

## Built-In Validation Rules

| Rule | Severity | Category | What It Checks |
| :--- | :--- | :--- | :--- |
| `UT001` | `ERR` | Completeness | Missing required UTM parameters (`utm_source`, `utm_medium`, `utm_campaign`) |
| `UT002` | `ERR` | Taxonomy Contract | Disallowed `utm_source`, `utm_medium`, or invalid `source/medium` pair vs. `taxonomy.json` |
| `UT003` | `ERR` | Formatting | Uppercase characters (when `enforce_lowercase: true`) and spaces in UTM values |
| `UT004` | `ERR` / `WARN` | Naming Convention | `utm_campaign` or custom param regex failures and max parameter length violations |
| `UT005` | `ERR` | Attribution Integrity | Internal-UTM detection on internal HTML/Markdown links or same-domain links |
| `UT006` | `ERR` | Privacy & Security | Emails, phone numbers, SSNs, or sensitive query keys (`email=`, `phone=`, `token=`) in URLs |
| `UT007` | `ERR` / `WARN` | Parameter Hygiene | Duplicate UTM keys, empty values, misspelled `utm_*` keys, and unknown UTM parameters |
| `UT008` | `ERR` / `WARN` | URL Structure | `#fragment?utm_...` ordering errors, duplicate `?` query separators, and `http://` links |
| `UT009` | `WARN` | GA4 Attribution | GA4 Default Channel Grouping classifies `source/medium` as `Unassigned` |

---

## Using With AI Agents (Antigravity, Claude Code, Codex)

Built on the 3-layer cross-agent pattern (validated in CI with [`skill-lint`](https://github.com/ccorniuk/skill-lint)):

1. **Deterministic Core (`src/utm_taxonomy_lint/`):** Runs locally in any terminal, spreadsheet export pipeline, or CI check with zero API keys.
2. **Portable Skill (`skills/utm-taxonomy-lint/SKILL.md`):** Drop into `~/.gemini/config/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, or `~/.agents/skills/`.
3. **Thin Repo Adapters (`AGENTS.md`, `CLAUDE.md`):** Short pointers to one canonical source of truth.

---

## License

MIT License. Copyright (c) 2026 Cameron Corniuk.
