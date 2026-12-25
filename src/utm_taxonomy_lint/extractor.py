"""Extract URLs with line/row provenance from URLs, CSV, Markdown, HTML, and stdin."""

from __future__ import annotations

import csv
import html as html_lib
import io
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from .models import ExtractedURL

URL_PREFIX_RE = re.compile(r"^https?://", re.IGNORECASE)
MD_AUTOLINK_RE = re.compile(r"<(https?://[^>\s]+)>", re.IGNORECASE)
BARE_URL_RE = re.compile(r"(?<![\"'=])(https?://[^\s<>\"'\]]+)", re.IGNORECASE)
FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
HTML_FRAGMENT_PREFIXES = (
    "<!doctype html",
    "<html",
    "<a ",
    "<div",
    "<nav",
    "<body",
    "<p>",
    "<p ",
    "<table>",
    "<table ",
    "<!--",
    "<main",
    "<header",
    "<footer",
    "<section",
    "<ul>",
    "<ul ",
    "<ol>",
    "<ol ",
)
BLOCKED_SCHEMES = ("#", "mailto:", "tel:", "javascript:", "data:", "vbscript:")

URL_COLUMN_NAMES = {
    "url",
    "final_url",
    "final url",
    "destination_url",
    "destination url",
    "landing_page",
    "landing page",
    "link",
    "href",
    "campaign_url",
    "campaign url",
    "base_url",
    "base url",
}

SCAN_EXTENSIONS = {".csv", ".tsv", ".md", ".markdown", ".html", ".htm", ".txt"}


def _is_blocked_url(url: str) -> bool:
    return url.strip().lower().startswith(BLOCKED_SCHEMES)


def _trim_bare_url(url: str) -> str:
    cleaned = url.rstrip(".,;:!?")
    # Drop trailing ')' only when unmatched (preserves Wikipedia-style balanced parens).
    while cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
        cleaned = cleaned[:-1].rstrip(".,;:!?")
    return cleaned


def _extract_md_inline_links(line: str) -> tuple[list[str], str]:
    """Extract inline Markdown links (supporting linked images and balanced parens).

    Returns (extracted_urls, line_with_matched_constructs_blanked).
    """
    urls: list[str] = []
    out: list[str] = []
    i = 0
    n = len(line)

    while i < n:
        is_image = False
        start = i
        if line[i] == "!" and i + 1 < n and line[i + 1] == "[":
            is_image = True
            bracket_start = i + 1
        elif line[i] == "[":
            bracket_start = i
        else:
            out.append(line[i])
            i += 1
            continue

        # Match closing ']' allowing nested brackets (e.g. [![alt](img)](url)).
        depth = 0
        j = bracket_start
        while j < n:
            if line[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if line[j] == "[":
                depth += 1
            elif line[j] == "]":
                depth -= 1
                if depth == 0:
                    break
            j += 1

        if depth != 0 or j + 1 >= n or line[j + 1] != "(":
            out.append(line[start])
            i = start + 1
            continue

        # Parse destination inside '(...)' with balanced parentheses and optional title.
        k = j + 2
        while k < n and line[k].isspace():
            k += 1
        url_start = k
        paren_depth = 0
        while k < n:
            ch = line[k]
            if ch == "\\" and k + 1 < n:
                k += 2
                continue
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                if paren_depth == 0:
                    break
                paren_depth -= 1
            elif ch.isspace() and paren_depth == 0:
                break
            k += 1

        raw_dest = line[url_start:k].strip()
        if raw_dest.startswith("<") and raw_dest.endswith(">"):
            raw_dest = raw_dest[1:-1].strip()

        # Advance past optional link title to closing ')'.
        close_idx = k
        while close_idx < n and line[close_idx] != ")":
            close_idx += 1
        if close_idx >= n:
            out.append(line[start])
            i = start + 1
            continue

        if not is_image and raw_dest:
            urls.append(html_lib.unescape(raw_dest))

        out.append(" " * (close_idx + 1 - start))
        i = close_idx + 1

    return urls, "".join(out)


class _HTMLLinkParser(HTMLParser):
    def __init__(self, source: str, context: str, source_domain: str) -> None:
        super().__init__()
        self.source = source
        self.context = context
        self.source_domain = source_domain
        self.items: list[ExtractedURL] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        target_attr = None
        if tag_l in {"a", "area", "link"}:
            target_attr = "href"
        elif tag_l == "form":
            target_attr = "action"
        if not target_attr:
            return
        line, _ = self.getpos()
        for attr, val in attrs:
            if attr.lower() == target_attr and val:
                cleaned = val.strip()
                if _is_blocked_url(cleaned):
                    continue
                if URL_PREFIX_RE.match(cleaned) or "utm_" in cleaned.lower():
                    self.items.append(
                        ExtractedURL(
                            url=cleaned,
                            source=self.source,
                            location=f"line {line} (<{tag_l} {target_attr}>)",
                            context=self.context,
                            source_domain=self.source_domain,
                        )
                    )


def extract_from_html(
    text: str,
    source: str,
    *,
    context: str = "external",
    source_domain: str = "",
) -> list[ExtractedURL]:
    parser = _HTMLLinkParser(source=source, context=context, source_domain=source_domain)
    parser.feed(text)
    return parser.items


def extract_from_markdown(
    text: str,
    source: str,
    *,
    context: str = "external",
    source_domain: str = "",
) -> list[ExtractedURL]:
    items: list[ExtractedURL] = []
    seen_on_line: set[tuple[int, str]] = set()
    in_fence = False
    html_lines: list[str] = []

    for line_no, line in enumerate(text.splitlines(), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            html_lines.append("")
            continue
        if in_fence:
            html_lines.append("")
            continue
        html_lines.append(line)

        found_on_line, stripped_line = _extract_md_inline_links(line)
        for match in MD_AUTOLINK_RE.finditer(stripped_line):
            found_on_line.append(html_lib.unescape(match.group(1).strip()))
        stripped_line = MD_AUTOLINK_RE.sub(" ", stripped_line)

        # Skip inline HTML tag attributes when scanning bare URLs (handled by HTML parser below).
        bare_scan_line = re.sub(r"<[^>]+>", " ", stripped_line)
        for match in BARE_URL_RE.finditer(bare_scan_line):
            url = _trim_bare_url(html_lib.unescape(match.group(1)))
            found_on_line.append(url)

        for url in found_on_line:
            if _is_blocked_url(url):
                continue
            if URL_PREFIX_RE.match(url) or "utm_" in url.lower():
                key = (line_no, url)
                if key not in seen_on_line:
                    seen_on_line.add(key)
                    items.append(
                        ExtractedURL(
                            url=url,
                            source=source,
                            location=f"line {line_no}",
                            context=context,
                            source_domain=source_domain,
                        )
                    )

    # Also extract embedded HTML <a href>, <area href>, <link href>, <form action> outside code fences.
    html_text = "\n".join(html_lines)
    if "<" in html_text:
        html_parser = _HTMLLinkParser(source=source, context=context, source_domain=source_domain)
        html_parser.feed(html_text)
        for html_item in html_parser.items:
            line_match = re.match(r"line (\d+)", html_item.location)
            ln = int(line_match.group(1)) if line_match else 0
            key = (ln, html_item.url)
            if key not in seen_on_line:
                seen_on_line.add(key)
                items.append(html_item)

    items.sort(key=lambda it: int(re.match(r"line (\d+)", it.location).group(1)) if re.match(r"line (\d+)", it.location) else 0)
    return items


def _detect_csv_delimiter(text: str, source: str) -> str:
    if source.lower().endswith(".tsv"):
        return "\t"
    first_line = text.splitlines()[0] if text.splitlines() else ""
    if "\t" in first_line and "," not in first_line:
        return "\t"
    return ","


def extract_from_csv(
    text: str,
    source: str,
    *,
    context: str = "external",
    source_domain: str = "",
    delimiter: str | None = None,
) -> list[ExtractedURL]:
    items: list[ExtractedURL] = []
    delim = delimiter if delimiter is not None else _detect_csv_delimiter(text, source)
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        return items

    headers = [h.strip() for h in reader.fieldnames if h is not None]
    lower_map = {h.lower(): h for h in headers}
    utm_cols = [h for h in headers if h.lower().startswith("utm_")]
    base_col = next((lower_map[c] for c in ("base_url", "base url", "landing_page", "landing page", "url") if c in lower_map), None)

    for row_idx, raw_row in enumerate(reader, start=2):
        row = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}

        assembled_base = False
        # Case 1: Structured campaign sheet with base_url + separate utm_* columns
        if base_col and utm_cols and row.get(base_col):
            base_val = row[base_col]
            has_col_utms = any(row.get(c) for c in utm_cols)
            if has_col_utms and "utm_" not in base_val.lower():
                parts = urlsplit(base_val)
                # Preserve header casing so uppercase UTM_* columns are caught by UT003.
                params = [(c, row[c]) for c in utm_cols if row.get(c) != ""]
                query = parts.query
                extra = urlencode(params)
                combined_q = f"{query}&{extra}" if query else extra
                assembled = urlunsplit((parts.scheme, parts.netloc, parts.path, combined_q, parts.fragment))
                items.append(
                    ExtractedURL(
                        url=assembled,
                        source=source,
                        location=f"row {row_idx} ({base_col} + utm columns)",
                        context=context,
                        source_domain=source_domain,
                    )
                )
                assembled_base = True

        # Case 2: Scan URL columns or any cell starting with http(s)://
        # When Case 1 assembled from base_col, still scan other columns like final_url.
        for header in headers:
            if assembled_base and header == base_col:
                continue
            val = row.get(header, "")
            if not val:
                continue
            if header.lower() in URL_COLUMN_NAMES or URL_PREFIX_RE.match(val):
                if URL_PREFIX_RE.match(val) or "utm_" in val.lower():
                    items.append(
                        ExtractedURL(
                            url=val,
                            source=source,
                            location=f"row {row_idx} ({header})",
                            context=context,
                            source_domain=source_domain,
                        )
                    )
    return items


def extract_from_lines(
    text: str,
    source: str,
    *,
    context: str = "external",
    source_domain: str = "",
) -> list[ExtractedURL]:
    items: list[ExtractedURL] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if URL_PREFIX_RE.match(line) or "utm_" in line.lower():
            items.append(
                ExtractedURL(
                    url=line,
                    source=source,
                    location=f"line {line_no}",
                    context=context,
                    source_domain=source_domain,
                )
            )
    return items


def _detect_stdin_format(text: str) -> str:
    stripped = text.lstrip("\ufeff").lstrip()
    lower = stripped.lower()
    if lower.startswith(HTML_FRAGMENT_PREFIXES):
        return "html"
    if "](" in stripped:
        return "markdown"
    first_line = stripped.splitlines()[0] if stripped else ""
    if ("," in first_line or "\t" in first_line) and not URL_PREFIX_RE.match(first_line):
        return "csv"
    return "url"


def extract_targets(
    targets: list[str],
    *,
    input_format: str = "auto",
    context: str = "external",
    source_domain: str = "",
) -> tuple[list[str], list[ExtractedURL]]:
    """Resolve CLI targets (URLs, files, directories, or '-' stdin) into ExtractedURL items."""
    sources: list[str] = []
    extracted: list[ExtractedURL] = []

    for idx, target in enumerate(targets, start=1):
        if target == "-":
            text = sys.stdin.read()
            sources.append("<stdin>")
            fmt = _detect_stdin_format(text) if input_format == "auto" else input_format
            if fmt == "html":
                extracted.extend(extract_from_html(text, "<stdin>", context=context, source_domain=source_domain))
            elif fmt == "csv":
                extracted.extend(extract_from_csv(text, "<stdin>", context=context, source_domain=source_domain))
            elif fmt == "markdown":
                extracted.extend(extract_from_markdown(text, "<stdin>", context=context, source_domain=source_domain))
            else:
                extracted.extend(extract_from_lines(text, "<stdin>", context=context, source_domain=source_domain))
            continue

        if URL_PREFIX_RE.match(target):
            sources.append(target)
            extracted.append(
                ExtractedURL(
                    url=target,
                    source="<cli>",
                    location=f"arg {idx}",
                    context=context,
                    source_domain=source_domain,
                )
            )
            continue

        path = Path(target)
        if not path.exists():
            raise FileNotFoundError(f"Input file or URL not found: {target}")

        files = (
            sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SCAN_EXTENSIONS)
            if path.is_dir()
            else [path]
        )

        for file_path in files:
            sources.append(str(file_path))
            text = file_path.read_text(encoding="utf-8-sig")
            suffix = file_path.suffix.lower()
            fmt = input_format
            if fmt == "auto":
                if suffix in {".html", ".htm"}:
                    fmt = "html"
                elif suffix in {".csv", ".tsv"}:
                    fmt = "csv"
                elif suffix in {".md", ".markdown"}:
                    fmt = "markdown"
                else:
                    fmt = "url"

            if fmt == "html":
                extracted.extend(extract_from_html(text, str(file_path), context=context, source_domain=source_domain))
            elif fmt == "csv":
                extracted.extend(extract_from_csv(text, str(file_path), context=context, source_domain=source_domain))
            elif fmt == "markdown":
                extracted.extend(extract_from_markdown(text, str(file_path), context=context, source_domain=source_domain))
            else:
                extracted.extend(extract_from_lines(text, str(file_path), context=context, source_domain=source_domain))

    return sources, extracted
