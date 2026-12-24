"""Structured SEC exhibit context. Tables stay tabular."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser


UNIT_RE = re.compile(r"\b(thousands?|millions?|billions?|trillions?)\b", re.I)


def sanitize_text(value: str) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def escape_for_review(value: str) -> str:
    return html.escape(sanitize_text(value), quote=True)


class _Table:
    def __init__(self, index: int, caption: str, heading: str):
        self.index = index
        self.caption = caption
        self.heading = heading
        self.rows: list[list[dict]] = []
        self._pending: list[dict] = []
        self._occupy: dict[tuple[int, int], dict] = {}

    def start_row(self):
        self._pending = []

    def add_cell(self, text: str, rowspan: int, colspan: int, header: bool):
        self._pending.append(
            {
                "text": sanitize_text(text),
                "rowspan": max(1, rowspan),
                "colspan": max(1, colspan),
                "header": header,
            }
        )

    def end_row(self):
        if not self._pending and not self.rows:
            return
        row_index = len(self.rows)
        grid: list[dict | None] = []
        col = 0
        pending = list(self._pending)
        while pending or any(self._occupy.get((row_index, c)) for c in range(col, col + 1)):
            held = self._occupy.get((row_index, col))
            if held is not None:
                grid.append(held)
                col += 1
                continue
            if not pending:
                break
            cell = pending.pop(0)
            placed = {
                "text": cell["text"],
                "header": cell["header"],
                "row": row_index,
                "col": col,
                "rowspan": cell["rowspan"],
                "colspan": cell["colspan"],
            }
            for dr in range(cell["rowspan"]):
                for dc in range(cell["colspan"]):
                    self._occupy[(row_index + dr, col + dc)] = placed
                    if dr == 0:
                        while len(grid) <= col + dc:
                            grid.append(None)
                        grid[col + dc] = placed
            col += cell["colspan"]
        self.rows.append([cell if cell is not None else {"text": "", "header": False, "row": row_index, "col": i} for i, cell in enumerate(grid)])
        self._pending = []


class ExhibitParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = ""
        self.paragraphs: list[dict] = []
        self.tables: list[_Table] = []
        self._capture = None
        self._buf: list[str] = []
        self._table: _Table | None = None
        self._cell_header = False
        self._rowspan = 1
        self._colspan = 1
        self._in_caption = False
        self._caption_buf: list[str] = []
        self._p_index = 0
        self._table_index = 0
        self._skip = 0
        self._in_table = 0
        self._block: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {k.lower(): v for k, v in attrs}
        if tag in {"script", "style"}:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in {"h1", "h2", "h3", "h4"}:
            self._flush_block()
            self._capture = "heading"
            self._buf = []
        elif tag == "table":
            self._flush_block()
            self._in_table += 1
            self._table_index += 1
            self._table = _Table(self._table_index, "", self.heading)
        elif not self._in_table and tag in {"p", "div", "li", "br", "tr"}:
            self._flush_block()
        elif tag == "caption" and self._table is not None:
            self._in_caption = True
            self._caption_buf = []
        elif tag == "tr" and self._table is not None:
            self._table.start_row()
        elif tag in {"td", "th"} and self._table is not None:
            self._capture = "cell"
            self._buf = []
            self._cell_header = tag == "th"
            self._rowspan = int(attrs.get("rowspan") or 1)
            self._colspan = int(attrs.get("colspan") or 1)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1
            return
        if self._skip:
            return
        if tag in {"h1", "h2", "h3", "h4"} and self._capture == "heading":
            self.heading = sanitize_text("".join(self._buf))
            self._capture = None
        elif tag == "caption" and self._table is not None:
            self._table.caption = sanitize_text("".join(self._caption_buf))
            self._in_caption = False
        elif tag in {"td", "th"} and self._table is not None and self._capture == "cell":
            self._table.add_cell("".join(self._buf), self._rowspan, self._colspan, self._cell_header)
            self._capture = None
        elif tag == "tr" and self._table is not None:
            self._table.end_row()
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
            self._in_table = max(0, self._in_table - 1)
        elif not self._in_table and tag in {"p", "div", "li", "h1", "h2", "h3", "h4"}:
            self._flush_block()

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_caption:
            self._caption_buf.append(data)
        elif self._capture:
            self._buf.append(data)
        elif not self._in_table:
            self._block.append(data)

    def _flush_block(self):
        text = sanitize_text("".join(self._block))
        self._block = []
        if not text:
            return
        self._p_index += 1
        self.paragraphs.append(
            {
                "locator": f"p:{self._p_index}",
                "text": text,
                "heading": self.heading,
            }
        )

    def close(self):
        self._flush_block()
        super().close()


def _table_unit(table: _Table) -> str:
    blob = " ".join([table.caption, table.heading] + [cell["text"] for row in table.rows[:2] for cell in row])
    found = UNIT_RE.findall(blob)
    units = {item.lower().rstrip("s") + ("s" if item.lower().endswith("s") else "") for item in found}
    # Normalize to plural canonical form used by UNIT_SCALE.
    canon = []
    for item in found:
        word = item.lower()
        if not word.endswith("s"):
            word += "s"
        if word not in canon:
            canon.append(word)
    if len(canon) == 1:
        return canon[0]
    return ""


def _column_headings(table: _Table) -> list[str]:
    if not table.rows:
        return []
    header_row = None
    for row in table.rows[:3]:
        texts = [cell["text"] for cell in row]
        if any(cell.get("header") for cell in row) or any(re.search(r"guidance|outlook|previous|prior|current|updated", text, re.I) for text in texts):
            header_row = texts
            break
    if header_row is None:
        header_row = [cell["text"] for cell in table.rows[0]]
    return header_row


def extract_document_context(html_text: str | bytes) -> dict:
    if isinstance(html_text, bytes):
        html_text = html_text.decode("utf-8", errors="replace")
    parser = ExhibitParser()
    parser.feed(html_text)
    parser.close()
    tables = []
    for table in parser.tables:
        headings = _column_headings(table)
        unit = _table_unit(table)
        cells = []
        for r, row in enumerate(table.rows):
            row_label = row[0]["text"] if row else ""
            for c, cell in enumerate(row):
                locator = f"table:{table.index}/row:{r}/col:{c}"
                cells.append(
                    {
                        "locator": locator,
                        "text": cell["text"],
                        "row_label": row_label,
                        "column_heading": headings[c] if c < len(headings) else "",
                        "caption": table.caption,
                        "heading": table.heading,
                        "table_unit": unit,
                        "header": bool(cell.get("header")),
                        "neighbor_rows": [
                            " | ".join(item["text"] for item in table.rows[k])
                            for k in range(max(0, r - 1), min(len(table.rows), r + 2))
                        ],
                    }
                )
        tables.append(
            {
                "index": table.index,
                "caption": table.caption,
                "heading": table.heading,
                "unit": unit,
                "column_headings": headings,
                "cells": cells,
            }
        )
    return {"headings": [p for p in []], "paragraphs": parser.paragraphs, "tables": tables, "section_heading_trace": parser.heading}
