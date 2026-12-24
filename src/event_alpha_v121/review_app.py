"""Offline human review server. Predictions stay hidden until a label is locked."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.event_alpha_v121.document_context import escape_for_review

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v121"
DB_PATH = OUT / "review_labels.sqlite"
QUEUE_PATH = OUT / "review_queue.json"
RECALL_PATH = OUT / "document_recall_queue.json"


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS labels (
            evidence_id TEXT PRIMARY KEY,
            reviewer TEXT NOT NULL,
            payload TEXT NOT NULL,
            locked INTEGER NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS label_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            evidence_id TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            payload TEXT NOT NULL,
            locked INTEGER NOT NULL,
            saved_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def save_label(evidence_id: str, reviewer: str, payload: dict, locked: bool, db_path: Path = DB_PATH) -> None:
    if not str(reviewer).strip() or str(reviewer).strip().lower() in {"nan", "none", "null"}:
        raise ValueError("Reviewer identity required")
    now = datetime.now(timezone.utc).isoformat()
    blob = json.dumps(payload, sort_keys=True)
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT locked FROM labels WHERE evidence_id = ?", (evidence_id,)).fetchone()
        if existing and int(existing[0]) == 1:
            raise ValueError("Label is locked")
        conn.execute(
            "INSERT INTO labels(evidence_id, reviewer, payload, locked, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(evidence_id) DO UPDATE SET reviewer=excluded.reviewer, payload=excluded.payload, locked=excluded.locked, updated_at=excluded.updated_at",
            (evidence_id, reviewer.strip(), blob, int(locked), now),
        )
        conn.execute(
            "INSERT INTO label_history(evidence_id, reviewer, payload, locked, saved_at) VALUES (?, ?, ?, ?, ?)",
            (evidence_id, reviewer.strip(), blob, int(locked), now),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def load_label(evidence_id: str, db_path: Path = DB_PATH):
    if not db_path.is_file():
        return None
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT reviewer, payload, locked FROM labels WHERE evidence_id = ?", (evidence_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {"reviewer": row[0], "payload": json.loads(row[1]), "locked": bool(row[2])}


def load_queue(path: Path = QUEUE_PATH) -> list[dict]:
    if not path.is_file():
        return []
    return json.loads(path.read_text())


PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>V12.1 guidance review</title>
<style>
body {{ font-family: sans-serif; margin: 24px; max-width: 980px; }}
.excerpt {{ white-space: pre-wrap; border: 1px solid #ccc; padding: 12px; }}
mark {{ background: #ffe08a; }}
label {{ display: block; margin-top: 8px; }}
</style></head>
<body>
<h1>Independent guidance review</h1>
<p>Progress: {progress}</p>
<p>{issuer} | {ticker} | accepted {accepted} | {accession}</p>
<p><a href="{sec_link}" rel="noreferrer">Official SEC source</a></p>
<div class="excerpt">{excerpt}</div>
<p>Table headings and neighboring rows</p>
<div class="excerpt">{neighbors}</div>
<p>Highlighted source evidence</p>
<div class="excerpt"><mark>{excerpt}</mark></div>
<form method="post" action="/save">
<input type="hidden" name="evidence_id" value="{evidence_id}">
<input type="hidden" name="index" value="{index}">
<label>Reviewer identifier <input name="reviewer" value="{reviewer}" required></label>
<label>Valid forward guidance?
<select name="human_is_valid_guidance"><option value="">Select</option><option {yes}>YES</option><option {no}>NO</option><option {uncertain}>UNCERTAIN</option></select></label>
<label>Metric <input name="human_metric" value="{human_metric}"></label>
<label>Accounting basis <input name="human_accounting_basis" value="{human_accounting_basis}"></label>
<label>Period type <input name="human_period_type" value="{human_period_type}"></label>
<label>Fiscal year <input name="human_fiscal_year" value="{human_fiscal_year}"></label>
<label>Period end <input name="human_period_end" value="{human_period_end}"></label>
<label>Currency <input name="human_currency" value="{human_currency}"></label>
<label>Units <input name="human_unit" value="{human_unit}"></label>
<label>Reporting scope <input name="human_reporting_scope" value="{human_reporting_scope}"></label>
<label>Low estimate <input name="human_guidance_low" value="{human_guidance_low}"></label>
<label>High estimate <input name="human_guidance_high" value="{human_guidance_high}"></label>
<label>Per-share basis <input name="human_per_share_basis" value="{human_per_share_basis}"></label>
<label>Guidance role <input name="human_guidance_role" value="{human_guidance_role}"></label>
<label>Metric definition <input name="human_metric_definition" value="{human_metric_definition}"></label>
<label>Notes <input name="human_notes" value="{human_notes}"></label>
<p>
<button name="action" value="save">Save</button>
<button name="action" value="lock">Save and lock</button>
<button name="action" value="skip">Uncertain / skip</button>
</p>
</form>
<p><a href="/item?i={prev}">Previous</a> | <a href="/item?i={next}">Next</a> | <a href="/summary">Summary</a></p>
<p>Keyboard: n next, p previous. Parser predictions stay hidden until a label is locked.</p>
{comparison}
<script>
document.addEventListener('keydown', function(e) {{
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
  if (e.key === 'n') location.href = '/item?i={next}';
  if (e.key === 'p') location.href = '/item?i={prev}';
}});
</script>
</body></html>
"""


def render_item(index: int, queue: list[dict], reveal: bool = False) -> str:
    if not queue:
        return "<html><body><p>Review queue is empty.</p></body></html>"
    index = max(0, min(index, len(queue) - 1))
    item = queue[index]
    saved = load_label(item["evidence_id"])
    excerpt = escape_for_review(item.get("source_excerpt", ""))
    neighbor_bits = [
        item.get("column_heading", ""),
        item.get("row_label", ""),
        item.get("table_caption", ""),
        item.get("neighbor_rows", ""),
    ]
    neighbors = escape_for_review(" | ".join(str(bit) for bit in neighbor_bits if bit))
    payload = saved["payload"] if saved else {}
    comparison = ""
    if reveal and saved and saved["locked"]:
        comparison = "<h2>Locked comparison</h2><pre>" + escape_for_review(json.dumps(item.get("prediction", {}), sort_keys=True)) + "</pre>"
    validity = str(payload.get("human_is_valid_guidance", ""))
    fields = {
        name: escape_for_review(str(payload.get(name, "")))
        for name in (
            "human_metric",
            "human_accounting_basis",
            "human_period_type",
            "human_fiscal_year",
            "human_period_end",
            "human_currency",
            "human_unit",
            "human_reporting_scope",
            "human_guidance_low",
            "human_guidance_high",
            "human_per_share_basis",
            "human_guidance_role",
            "human_metric_definition",
            "human_notes",
        )
    }
    return PAGE.format(
        yes="selected" if validity == "YES" else "",
        no="selected" if validity == "NO" else "",
        uncertain="selected" if validity == "UNCERTAIN" else "",
        **fields,
        progress=f"{index + 1} / {len(queue)}",
        issuer=escape_for_review(str(item.get("issuer_id", ""))),
        ticker=escape_for_review(str(item.get("ticker", ""))),
        accepted=escape_for_review(str(item.get("acceptance_timestamp", ""))),
        accession=escape_for_review(str(item.get("accession_number", ""))),
        sec_link=escape_for_review(item.get("sec_link", "")),
        excerpt=excerpt,
        neighbors=neighbors,
        evidence_id=escape_for_review(item["evidence_id"]),
        index=index,
        reviewer=escape_for_review(saved["reviewer"] if saved else ""),
        prev=max(0, index - 1),
        next=min(len(queue) - 1, index + 1),
        comparison=comparison,
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send(self, body: str, code: int = 200):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        queue = load_queue()
        if parsed.path == "/summary":
            conn = connect()
            n = conn.execute("SELECT COUNT(*) FROM labels WHERE locked = 1").fetchone()[0]
            conn.close()
            self._send(f"<html><body><p>Locked labels: {n}</p><p>Queue: {len(queue)}</p></body></html>")
            return
        if parsed.path == "/recall":
            recall = load_queue(RECALL_PATH)
            query = parse_qs(parsed.query)
            index = int(query.get("i", ["0"])[0])
            self._send(render_item(index, recall, reveal=False))
            return
        query = parse_qs(parsed.query)
        index = int(query.get("i", ["0"])[0])
        reveal = query.get("compare", ["0"])[0] == "1"
        self._send(render_item(index, queue, reveal=reveal))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        form = parse_qs(self.rfile.read(length).decode("utf-8"))
        evidence = form.get("evidence_id", [""])[0]
        reviewer = form.get("reviewer", [""])[0]
        action = form.get("action", ["save"])[0]
        payload = {key: values[0] for key, values in form.items()}
        if action == "skip":
            payload["human_is_valid_guidance"] = "UNCERTAIN"
        save_label(evidence, reviewer, payload, locked=(action == "lock"))
        index = int(form.get("index", ["0"])[0])
        self.send_response(303)
        self.send_header("Location", f"/item?i={index}")
        self.end_headers()


def serve(host: str = "127.0.0.1", port: int = 8121):
    if host != "127.0.0.1":
        raise ValueError("Review server binds to localhost only")
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"review http://{host}:{port}/item?i=0", flush=True)
    server.serve_forever()
