"""HTML context with section headings, nested tables, and origin cell IDs."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from src.event_alpha_v122.discovery import is_guidance_heading, is_section_boundary


def sanitize_text(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()


def escape_for_review(value: str) -> str:
    return html.escape(sanitize_text(value), quote=True)


class _Table:
    def __init__(self, index, heading, section):
        self.index = index
        self.heading = heading
        self.section = section
        self.caption = ""
        self.rows = []
        self.pending = []
        self.occupy = {}
        self.origin = 0

    def add_cell(self, text, rowspan, colspan, header):
        self.pending.append({"text": sanitize_text(text), "rowspan": max(1, rowspan), "colspan": max(1, colspan), "header": header})

    def end_row(self):
        row_index = len(self.rows)
        grid = []
        col = 0
        pending = list(self.pending)
        guard = 0
        while (pending or self.occupy.get((row_index, col)) is not None) and guard < 500:
            guard += 1
            held = self.occupy.get((row_index, col))
            if held is not None:
                grid.append(held)
                col += 1
                continue
            if not pending:
                break
            cell = pending.pop(0)
            self.origin += 1
            placed = {
                "text": cell["text"],
                "header": cell["header"],
                "origin_row": row_index,
                "origin_col": col,
                "origin_id": self.origin,
                "rowspan": cell["rowspan"],
                "colspan": cell["colspan"],
                "expanded": False,
            }
            for dr in range(cell["rowspan"]):
                for dc in range(cell["colspan"]):
                    item = placed if dr == 0 and dc == 0 else {**placed, "expanded": True}
                    self.occupy[(row_index + dr, col + dc)] = item
                    if dr == 0:
                        while len(grid) <= col + dc:
                            grid.append(None)
                        grid[col + dc] = item
            col += cell["colspan"]
        self.rows.append(grid)
        self.pending = []


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.section = ""
        self.paragraphs = []
        self.tables = []
        self.stack = []
        self.capture = None
        self.buf = []
        self.block = []
        self.caption = False
        self.caption_buf = []
        self.p_index = 0
        self.table_index = 0
        self.skip = 0
        self.header = False
        self.rowspan = 1
        self.colspan = 1

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {k.lower(): v for k, v in attrs}
        if tag in {"script", "style"}:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "table":
            self._flush()
            self.table_index += 1
            self.stack.append(_Table(self.table_index, self.section, self.section))
        elif tag == "caption" and self.stack:
            self.caption = True
            self.caption_buf = []
        elif tag == "tr" and self.stack:
            self.stack[-1].pending = []
        elif tag in {"td", "th"} and self.stack:
            self.capture = "cell"
            self.buf = []
            self.header = tag == "th"
            self.rowspan = int(attrs.get("rowspan") or 1)
            self.colspan = int(attrs.get("colspan") or 1)
        elif not self.stack and tag in {"p", "div", "li", "br", "h1", "h2", "h3", "h4"}:
            self._flush()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
            return
        if self.skip:
            return
        if tag == "caption" and self.stack:
            self.stack[-1].caption = sanitize_text("".join(self.caption_buf))
            self.caption = False
        elif tag in {"td", "th"} and self.stack and self.capture == "cell":
            self.stack[-1].add_cell("".join(self.buf), self.rowspan, self.colspan, self.header)
            self.capture = None
        elif tag == "tr" and self.stack:
            self.stack[-1].end_row()
        elif tag == "table" and self.stack:
            self.tables.append(self.stack.pop())
        elif not self.stack and tag in {"p", "div", "li", "h1", "h2", "h3", "h4"}:
            self._flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.caption:
            self.caption_buf.append(data)
        elif self.capture:
            self.buf.append(data)
        elif not self.stack:
            self.block.append(data)

    def _flush(self):
        text = sanitize_text("".join(self.block))
        self.block = []
        if not text:
            return
        if is_guidance_heading(text):
            self.section = text
        elif is_section_boundary(text):
            self.section = text
        self.p_index += 1
        self.paragraphs.append({"locator": f"p:{self.p_index}", "text": text, "section": self.section})

    def close(self):
        self._flush()
        super().close()


def extract_document_context(html_text):
    if isinstance(html_text, bytes):
        html_text = html_text.decode("utf-8", errors="replace")
    parser = Parser()
    parser.feed(html_text)
    parser.close()
    tables = []
    for table in parser.tables:
        cells = []
        for r, row in enumerate(table.rows):
            for c, cell in enumerate(row):
                if cell is None:
                    continue
                cells.append({
                    **cell,
                    "table_index": table.index,
                    "row": r,
                    "col": c,
                    "locator": f"table:{table.index}/origin:{cell['origin_id']}/row:{r}/col:{c}",
                })
        tables.append({
            "index": table.index,
            "caption": table.caption,
            "heading": table.heading,
            "section": table.section,
            "rows": table.rows,
            "cells": cells,
        })
    document_text = " ".join(p["text"] for p in parser.paragraphs)
    return {"paragraphs": parser.paragraphs, "tables": tables, "document_text": document_text}
