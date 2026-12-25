"""Reconstruct escaped source evidence from cached exhibits."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from src.event_alpha_v122.document_context import extract_document_context

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "outputs" / "event_v12" / "sec_cache"
ALLOWED_HOSTS = {"www.sec.gov", "sec.gov"}


def safe_text(value):
    return escape(str(value or ""), quote=True)


def render_table(headers, rows):
    heading = "".join(f"<th>{safe_text(value)}</th>" for value in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{safe_text(value)}</td>" for value in row) + "</tr>"
        for row in rows
    )
    return (
        "<div class='table-wrap'>"
        "<table>"
        f"<thead><tr>{heading}</tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table>"
        "</div>"
    )


def approved_sec_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    return parsed.scheme == "https" and parsed.hostname in ALLOWED_HOSTS


def exhibit_path(accession: str, cache: Path | None = None):
    folder = (cache or CACHE) / str(accession).replace("-", "")
    if not folder.is_dir():
        return None
    files = [path for path in folder.iterdir() if path.name not in {"index.htm", "meta.json"}]
    return files[0] if len(files) == 1 else None


def _cell_text(cell):
    if not cell:
        return ""
    return str(cell.get("text") or "")


def reconstruct_from_html(raw, item: dict) -> dict:
    link = item.get("sec_link") or ""
    result = {
        "status": "OK",
        "sec_link": link if approved_sec_url(link) else "",
        "heading": "",
        "previous": "",
        "target": "",
        "following": "",
        "denomination": "",
        "table_html": "",
        "footnotes": "",
        "document_text": "",
        "caption": "",
    }
    if raw is None:
        result["status"] = "EVIDENCE_RECONSTRUCTION_FAILED"
        return result
    context = extract_document_context(raw)
    paragraphs = context["paragraphs"]
    result["document_text"] = "\n\n".join(p["text"] for p in paragraphs)
    locator = str(item.get("source_locator") or "")
    para = re.match(r"p:(\d+)", locator)
    table = re.match(r"table:(\d+)(?:/origin:(\d+))?", locator)
    if para:
        index = int(para.group(1)) - 1
        if index < 0 or index >= len(paragraphs):
            result["status"] = "EVIDENCE_RECONSTRUCTION_FAILED"
            return result
        result["heading"] = paragraphs[index].get("section") or ""
        result["previous"] = paragraphs[index - 1]["text"] if index else ""
        result["target"] = paragraphs[index]["text"]
        result["following"] = paragraphs[index + 1]["text"] if index + 1 < len(paragraphs) else ""
    elif table:
        table_index = int(table.group(1))
        origin = int(table.group(2)) if table.group(2) else None
        chosen = next((t for t in context["tables"] if t["index"] == table_index), None)
        if chosen is None:
            result["status"] = "EVIDENCE_RECONSTRUCTION_FAILED"
            return result
        result["heading"] = chosen.get("section") or chosen.get("heading") or ""
        result["caption"] = chosen.get("caption") or ""
        result["target"] = result["caption"] or result["heading"]
        rows = chosen.get("rows") or []
        text_rows = [[_cell_text(cell) for cell in row] for row in rows]
        header_idx = 0
        metric_idx = 0
        if origin is not None:
            for r, row in enumerate(rows):
                if any(cell and cell.get("origin_id") == origin for cell in row):
                    metric_idx = r
                    break
        start = max(0, metric_idx - 2)
        end = min(len(text_rows), metric_idx + 3)
        headers = text_rows[header_idx] if text_rows else []
        body = text_rows[start:end]
        if start == 0 and body:
            body = body[1:] if len(body) > 1 else body
        result["table_html"] = render_table(headers, body)
        notes = [p["text"] for p in paragraphs if re.match(r"^(?:note|\(\d+\)|\d+\.)\b", p["text"], re.I)]
        result["footnotes"] = " ".join(notes[:4])
    else:
        hit = next((
            p for p in paragraphs
            if re.search(r"guidance|outlook|forecast|expect|anticipat|project|reaffirm|reiterat|raise|update|revise", p["text"], re.I)
        ), None)
        if hit is None:
            result["status"] = "EVIDENCE_RECONSTRUCTION_FAILED"
        else:
            idx = paragraphs.index(hit)
            result["heading"] = hit.get("section") or ""
            result["previous"] = paragraphs[idx - 1]["text"] if idx else ""
            result["target"] = hit["text"]
            result["following"] = paragraphs[idx + 1]["text"] if idx + 1 < len(paragraphs) else ""
    blob = " ".join([result["heading"], result["previous"], result["target"], result["following"], result["caption"]])
    money = re.search(
        r".{0,40}(?:U\.S\. dollars|dollars in millions|in millions|USD|CAD).{0,40}",
        blob + " " + result["document_text"][:1500],
        re.I,
    )
    result["denomination"] = money.group(0) if money else ""
    if not result["target"] and not result["table_html"]:
        result["status"] = "EVIDENCE_RECONSTRUCTION_FAILED"
    return result


def reconstruct(item: dict, cache: Path | None = None) -> dict:
    path = exhibit_path(item.get("accession_number", ""), cache=cache)
    if path is None:
        failed = reconstruct_from_html(None, item)
        return failed
    return reconstruct_from_html(path.read_bytes(), item)
