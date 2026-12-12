# Repository Guide (`utm-taxonomy-lint`)

`utm-taxonomy-lint` is a zero-dependency Python 3.10+ CLI that validates campaign URLs, CSVs, Markdown, and HTML against a single `taxonomy.json` contract and provides a safe `utm build` link builder.

## Engineering Rules

- **Zero third-party dependencies:** Use Python standard library modules only inside `src/utm_taxonomy_lint/`.
- **Preserve exact provenance:** Keep exact line numbers for Markdown/HTML and row/column references for CSVs so every finding is immediately actionable.
- **Refuse invalid builds:** `utm build` must validate assembled URLs against `taxonomy.json` and exit non-zero when any contract or PII rule fails.

## Common Commands

- Install editable: `python -m pip install --no-deps -e .`
- Run test suite: `python -m unittest discover -s tests -v`
- Validate skills: `python -m skill_lint . --strict --min-score 100`

## Verification

Before committing, confirm unit tests pass, live CLI smoke tests pass (including stdin `-` and `utm build`), and `python -m skill_lint . --strict --min-score 100` exits `0`.
