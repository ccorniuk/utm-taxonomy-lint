---
name: utm-taxonomy-lint
description: >-
  Validate campaign URLs, CSV sheets, Markdown drafts, and HTML pages against
  a single taxonomy.json contract, predict GA4 Default Channel Grouping
  (catching Unassigned traffic), and build safe UTM links with `utm build`.
  Use when checking allowed sources/mediums, source-medium pairs, lowercase
  and naming regex rules, internal-UTM attribution overwrites, or PII-in-URL leaks.
---

# UTM Taxonomy Lint — Contract-Driven Attribution Validator & Builder

Run `utm` (or `utm-taxonomy-lint` / `python -m utm_taxonomy_lint`) to validate campaign links across URLs, CSV sheets, Markdown drafts, and HTML pages, predict GA4 Default Channel Grouping before launch, and generate contract-enforced campaign URLs against one `taxonomy.json`.

## Non-Negotiable Rules

- **One contract (`taxonomy.json`):** Always validate and build against the team's `taxonomy.json` rather than inventing ad-hoc `utm_source` or `utm_medium` values.
- **Zero internal UTMs (`UT005`):** Never add UTM parameters to internal website navigation, hero banners, or in-app CTAs. Internal UTMs do not start a new GA4 session, but they overwrite campaign attribution for subsequent events/conversions and pollute campaign reports.
- **Zero PII in URLs (`UT006`):** Reject any link containing email addresses, phone numbers, SSNs, or sensitive query keys (`email=`, `phone=`, `token=`, `password=`).
- **Catch GA4 Unassigned before launch (`UT009`):** Check predicted GA4 channels with `utm channel` or `utm lint` so campaign traffic never lands in `Unassigned` unexpectedly.

## Workflow

1. **Create or inspect the team's `taxonomy.json` contract:**
   ```bash
   utm init
   ```

2. **Predict how GA4 will classify a source/medium pair or URL:**
   ```bash
   utm channel linkedin paid-social
   utm channel event qr --fail-unassigned
   ```

3. **Lint campaign sheets, Markdown drafts, HTML pages, or raw URLs:**
   ```bash
   utm lint campaigns.csv --config taxonomy.json
   utm lint content/ --config taxonomy.json --format markdown --output utm-audit.md
   utm lint site/nav.html --config taxonomy.json --context internal
   ```

4. **Build validated campaign URLs safely (`utm build`):**
   ```bash
   utm build \
     --url "https://example.com/demo" \
     --source newsletter \
     --campaign "2026 Q2 Launch" \
     --normalize --verbose \
     --config taxonomy.json
   ```
   When `source_medium_pairs` maps a source to a single medium (such as `newsletter -> ["email"]`), `--medium` is inferred automatically. Use `--sep _` if your team uses underscores, or `--csv campaign-plan.csv` for batch builds.

5. **Triage findings in priority order:**
   - Fix `ERROR` findings first: PII in URLs (`UT006`), internal UTMs (`UT005`), disallowed sources/mediums/pairs (`UT002`), uppercase/spaces (`UT003`), regex failures (`UT004`), and broken `#fragment?utm_...` ordering (`UT008`).
   - Review `WARNING` findings next: GA4 `Unassigned` risk (`UT009`), empty or misspelled `utm_*` keys (`UT007`), and `http://` links (`UT008`).

## Proof of Done

- `utm lint` exits `0` with `0%` Attribution Leakage and zero `ERROR` findings (and zero `WARNING` findings under `--strict`).
- Every campaign URL produced by `utm build` passes `taxonomy.json` validation and maps to the intended GA4 Default Channel Group.
