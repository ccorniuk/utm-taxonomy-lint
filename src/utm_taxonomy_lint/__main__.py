"""Allow running with `python -m utm_taxonomy_lint`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
