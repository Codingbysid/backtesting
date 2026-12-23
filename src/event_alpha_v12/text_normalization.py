"""Deterministic HTML normalization & block extraction for SEC 8-K exhibits."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from bs4 import BeautifulSoup, Tag


def normalize_text(value: Any) -> str:
    """Normalize unicode typography and collapse whitespace deterministically."""
    value = unicodedata.normalize("NFKC", str(value))
    replacements = {
        "\u00a0": " ",
        "\u200b": "",
        "\u2009": " ",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u2019": "'",
        "\u2018": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
    for old, new in replacements.items():
        value = value.replace(old, new)
    return re.sub(r"\s+", " ", value).strip()


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 hash of raw document bytes."""
    return hashlib.sha256(data).hexdigest()


def _unwrap_inline_xbrl(soup: BeautifulSoup) -> None:
    """Unwrap inline XBRL tags (ix:nonfraction, ix:nonnumeric, etc.) keeping text."""
    for tag in list(soup.find_all(re.compile(r"^ix:", re.I))):
        if tag.name.lower() in {"ix:header", "ix:hidden", "ix:resources", "ix:references"}:
            tag.decompose()
        else:
            tag.unwrap()


def _expand_table_rows(table: Tag) -> list[list[str]]:
    """Expand a table's rows preserving rowspan and colspan without fabricating missing links."""
    trs = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
    if not trs:
        return []

    grid: dict[tuple[int, int], str] = {}
    max_col = 0
    for r_idx, tr in enumerate(trs):
        cells = tr.find_all(["th", "td"], recursive=False)
        c_idx = 0
        for cell in cells:
            while (r_idx, c_idx) in grid:
                c_idx += 1
            text = normalize_text(cell.get_text(" ", strip=True))
            try:
                colspan = max(1, min(int(cell.get("colspan", 1)), 20))
            except (TypeError, ValueError):
                colspan = 1
            try:
                rowspan = max(1, min(int(cell.get("rowspan", 1)), 20))
            except (TypeError, ValueError):
                rowspan = 1
            for dr in range(rowspan):
                for dc in range(colspan):
                    # Preserve original text only on origin for colspan/rowspan?
                    # For header alignment, repeat header/rowspan label carefully.
                    if dr == 0 and dc == 0:
                        grid[(r_idx + dr, c_idx + dc)] = text
                    elif cell.name == "th" or r_idx <= 2:
                        grid[(r_idx + dr, c_idx + dc)] = text
                    elif dc == 0 and dr > 0:
                        grid[(r_idx + dr, c_idx + dc)] = text
                    else:
                        grid[(r_idx + dr, c_idx + dc)] = ""
            c_idx += colspan
            if c_idx > max_col:
                max_col = c_idx

    rows: list[list[str]] = []
    for r_idx in range(len(trs)):
        raw_row = [grid.get((r_idx, c), "") for c in range(max_col)]
        merged = _merge_split_currency_cells(raw_row)
        if any(cell for cell in merged):
            rows.append(merged)
    return rows


def _merge_split_currency_cells(cells: list[str]) -> list[str]:
    """Attach standalone '$' / '(' / ')' cells to adjacent numeric cells cleanly."""
    if not cells:
        return []
    out: list[str] = []
    i = 0
    while i < len(cells):
        cur = cells[i].strip()
        if cur in {"$", "($", "USD"} and i + 1 < len(cells):
            nxt = cells[i + 1].strip()
            if nxt and re.match(r"^\(?[\d,.]+", nxt):
                out.append(f"{cur}{nxt}")
                i += 2
                continue
        if cur == ")" and out and re.match(r"^\(?\$?[\d,.]+$", out[-1]):
            out[-1] = f"{out[-1]})"
            i += 1
            continue
        out.append(cur)
        i += 1
    return out


def _looks_like_range_pair(a: str, b: str) -> bool:
    return bool(re.match(r"^\(?\$?\d[\d,.]*\)?$", a) and re.match(r"^\(?\$?\d[\d,.]*\)?$", b))


def _row_to_statement(row: list[str]) -> str:
    """Render a table row as a readable line preserving separate range endpoints."""
    non_empty = [c for c in row if c]
    if not non_empty:
        return ""
    tokens: list[str] = []
    i = 0
    while i < len(non_empty):
        cur = non_empty[i]
        if (
            cur.lower() in {"-", "to", "through", "–", "—"}
            and i > 0
            and i + 1 < len(non_empty)
            and _looks_like_range_pair(non_empty[i - 1], non_empty[i + 1])
        ):
            tokens[-1] = f"{tokens[-1]} to {non_empty[i + 1]}"
            i += 2
            continue
        tokens.append(cur)
        i += 1
    return " | ".join(tokens)


def _table_header_context(rows: list[list[str]]) -> str:
    """Extract likely header/fiscal-period lines from top rows of a table."""
    period_re = re.compile(
        r"\b(fy\s*\d{2,4}|fiscal\s+(?:year\s+)?\d{4}|q[1-4]\s*\d{2,4}|"
        r"20\d{2}|guidance|outlook|updated|prior|previous|range|low|high|"
        r"gaap|non-?gaap|adjusted|millions|billions|thousands)\b",
        re.I,
    )
    headers: list[str] = []
    for row in rows[:3]:
        joined = " | ".join(c for c in row if c)
        if joined and period_re.search(joined):
            headers.append(joined)
    return " // ".join(headers)


def _is_leaf_div(node: Tag) -> bool:
    """True if a div acts as a paragraph block (no nested structural block children)."""
    for child in node.find_all(["div", "p", "table", "h1", "h2", "h3", "h4", "ul", "ol", "li"], recursive=False):
        if child is not None:
            return False
    return True


def _is_bold_heading_div(node: Tag, text: str) -> bool:
    if len(text) > 140 or len(text) < 3:
        return False
    style = str(node.get("style", "")).lower()
    if "font-weight:bold" in style or "font-weight: bold" in style or "font-weight:700" in style:
        return True
    first = node.find(["b", "strong"])
    if first and normalize_text(first.get_text(" ", strip=True)) == text:
        return True
    return False


def extract_document_blocks(html: str | bytes) -> list[dict[str, Any]]:
    """Extract ordered, deduplicated structured blocks preserving headings and tables."""
    if isinstance(html, bytes):
        html = html.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        element.decompose()
    _unwrap_inline_xbrl(soup)

    blocks: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    heading = ""

    def _add_block(payload: dict[str, Any], dedupe_key: str) -> None:
        h = hashlib.sha256(dedupe_key.encode("utf-8", errors="ignore")).hexdigest()[:24]
        if h in seen_hashes:
            return
        seen_hashes.add(h)
        payload["block_id"] = len(blocks)
        blocks.append(payload)

    target_tags = ["h1", "h2", "h3", "h4", "p", "li", "table", "div"]
    for node in soup.find_all(target_tags):
        if node.name != "table" and node.find_parent("table") is not None:
            continue

        if node.name in ("h1", "h2", "h3", "h4"):
            h_txt = normalize_text(node.get_text(" ", strip=True))
            if h_txt:
                heading = h_txt
            continue

        if node.name == "table":
            # Also handle nested tables separately by reading direct rows here;
            # nested tables will be visited independently by find_all.
            rows = _expand_table_rows(node)
            if not rows:
                continue
            header_ctx = _table_header_context(rows)
            row_lines = [_row_to_statement(r) for r in rows]
            row_lines = [ln for ln in row_lines if ln]
            if not row_lines:
                continue
            sig = f"table|{heading}|" + "\n".join(row_lines)
            _add_block(
                {
                    "kind": "table",
                    "heading": heading,
                    "table_headers": header_ctx,
                    "rows": rows,
                    "row_lines": row_lines,
                },
                sig,
            )
            continue

        if node.name == "div":
            if not _is_leaf_div(node):
                continue
            text = normalize_text(node.get_text(" ", strip=True))
            if not text:
                continue
            if _is_bold_heading_div(node, text):
                heading = text
                continue
            _add_block(
                {"kind": "text", "heading": heading, "text": text},
                f"text|{heading}|{text}",
            )
            continue

        # p or li
        text = normalize_text(node.get_text(" ", strip=True))
        if not text:
            continue
        _add_block(
            {"kind": "text", "heading": heading, "text": text},
            f"text|{heading}|{text}",
        )

    return blocks


def parse_parenthetical_negative(raw: str) -> tuple[str, bool]:
    """Convert '(1.25)' or '($1.25)' into ('1.25', True)."""
    s = normalize_text(raw)
    m = re.match(r"^\(\s*\$?\s*([\d,]+(?:\.\d+)?)\s*\)$", s)
    if m:
        return m.group(1), True
    return s, False
