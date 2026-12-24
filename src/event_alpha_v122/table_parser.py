"""Guidance-table reconstruction. Expanded span cells are not re-extracted."""

from __future__ import annotations

import re

from src.event_alpha_v122.discovery import FORWARD, GUIDANCE_HEADING, HISTORICAL, METRIC, RECONCILE
from src.event_alpha_v122.numeric import extract_estimate

EMPTY_CELL = re.compile(r"^(?:\s*|[$€£¥%]|[-–—]|\(?\d{1,2}\)?[.]?)$")
LOW_HEAD = re.compile(r"\b(low|minimum|min)\b", re.I)
HIGH_HEAD = re.compile(r"\b(high|maximum|max)\b", re.I)
YEARISH = re.compile(r"^(?:FY\s*)?(?:19|20)\d{2}$", re.I)


def find_metric_label(cells, metric_pattern=METRIC):
    for i, cell in enumerate(cells):
        text = str(cell.get("text", "")).strip()
        if EMPTY_CELL.fullmatch(text):
            continue
        if metric_pattern.search(text):
            return i, text
    return None, None


def unique_origin_cells(cells):
    seen = set()
    for cell in cells:
        key = (cell["table_index"], cell["origin_row"], cell["origin_col"])
        if key in seen:
            continue
        seen.add(key)
        yield cell


def _header_map(table):
    rows = table["rows"]
    headers = [""] * (max((len(row) for row in rows), default=0))
    header_rows = 0
    for row in rows[:3]:
        texts = [(cell or {}).get("text", "") for cell in row]
        joined = " ".join(texts)
        looks_header = any((cell or {}).get("header") for cell in row) or bool(re.search(r"guidance|outlook|previous|prior|current|low|high|updated", joined, re.I))
        if not looks_header and header_rows:
            break
        if not looks_header and header_rows == 0 and not any(YEARISH.match(text.strip()) for text in texts):
            break
        header_rows += 1
        for i, text in enumerate(texts):
            if text and not EMPTY_CELL.fullmatch(text):
                headers[i] = (headers[i] + " " + text).strip()
    return headers, header_rows


def table_is_prospective(table) -> bool:
    headers, _ = _header_map(table)
    blob = " ".join([table.get("section") or "", table.get("caption") or "", table.get("heading") or "", " ".join(headers)])
    if RECONCILE.search(blob) and not re.search(r"guidance|outlook", blob, re.I):
        return False
    if HISTORICAL.search(blob) and not (GUIDANCE_HEADING.search(blob) or FORWARD.search(blob)):
        return False
    return bool(GUIDANCE_HEADING.search(blob) or FORWARD.search(blob))


def extract_table_observations(table) -> tuple[list[dict], dict]:
    counts = {"numeric_cells_scanned": 0, "prospective_table_regions": 0, "eligible_metric_rows": 0, "numeric_ranges_extracted": 0}
    headers, header_rows = _header_map(table)
    prospective = table_is_prospective(table)
    if prospective:
        counts["prospective_table_regions"] = 1
    observations = []
    rows = table["rows"]
    low_cols = [i for i, head in enumerate(headers) if LOW_HEAD.search(head or "")]
    high_cols = [i for i, head in enumerate(headers) if HIGH_HEAD.search(head or "")]
    for r, row in enumerate(rows):
        if r < header_rows:
            continue
        cells = [cell for cell in row if cell is not None]
        origins = list(unique_origin_cells([{**cell, "table_index": table["index"]} for cell in cells if not cell.get("expanded")]))
        for cell in origins:
            if re.search(r"\d", cell.get("text") or ""):
                counts["numeric_cells_scanned"] += 1
        if not prospective:
            continue
        _, label = find_metric_label(origins)
        if not label:
            continue
        counts["eligible_metric_rows"] += 1
        paired = set()
        if low_cols and high_cols:
            low_cell = next((cell for cell in origins if cell["origin_col"] == low_cols[0]), None)
            high_cell = next((cell for cell in origins if cell["origin_col"] == high_cols[0]), None)
            if low_cell and high_cell:
                low_est = extract_estimate(low_cell["text"])
                high_est = extract_estimate(high_cell["text"])
                # Separate bound columns are single numbers, not ranges.
                low_num = re.search(r"-?\d[\d,]*(?:\.\d+)?", low_cell["text"] or "")
                high_num = re.search(r"-?\d[\d,]*(?:\.\d+)?", high_cell["text"] or "")
                if low_num and high_num:
                    observations.append({
                        "text": f"{low_cell['text']} to {high_cell['text']}",
                        "row_label": label,
                        "column": f"{headers[low_cols[0]]} {headers[high_cols[0]]}",
                        "locator": f"table:{table['index']}/row:{r}/low:{low_cell['origin_col']}/high:{high_cell['origin_col']}",
                        "heading": table.get("section") or "",
                        "caption": table.get("caption") or "",
                        "source_type": "TABLE",
                    })
                    counts["numeric_ranges_extracted"] += 1
                    paired.update({low_cell["origin_id"], high_cell["origin_id"]})
        for cell in origins:
            if cell["origin_id"] in paired or cell.get("header"):
                continue
            text = cell.get("text") or ""
            if not re.search(r"\d", text) or EMPTY_CELL.fullmatch(text) or YEARISH.match(text.strip()):
                continue
            estimate = extract_estimate(text)
            if not estimate or estimate.get("reject"):
                continue
            column = headers[cell["origin_col"]] if cell["origin_col"] < len(headers) else ""
            observations.append({
                "text": text,
                "row_label": label,
                "column": column,
                "locator": f"table:{table['index']}/origin:{cell['origin_id']}",
                "heading": table.get("section") or "",
                "caption": table.get("caption") or "",
                "source_type": "TABLE",
            })
            counts["numeric_ranges_extracted"] += 1
    return observations, counts
