"""Isolated V12.3 review server. Labels store compatibility fields."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.event_alpha_v122.document_context import escape_for_review

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v123"
DB_PATH = OUT / "diagnostic_labels.sqlite"
QUEUE_PATH = OUT / "diagnostic_review.json"


def connect(db_path=DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS labels (
            evidence_id TEXT PRIMARY KEY,
            prediction_id TEXT,
            document_sha256 TEXT,
            parser_version TEXT,
            manifest_hash TEXT,
            reviewer TEXT NOT NULL,
            payload TEXT NOT NULL,
            locked INTEGER NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    conn.commit()
    return conn


def save_label(item, reviewer, payload, locked, db_path=DB_PATH):
    if not str(reviewer).strip() or str(reviewer).strip().lower() in {"nan", "none", "null"}:
        raise ValueError("Reviewer identity required")
    conn = connect(db_path)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO labels(evidence_id, prediction_id, document_sha256, parser_version, manifest_hash, reviewer, payload, locked, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(evidence_id) DO UPDATE SET payload=excluded.payload, locked=excluded.locked, updated_at=excluded.updated_at""",
        (
            item["evidence_id"], item.get("prediction_id"), item.get("document_sha256"), item.get("parser_version"),
            item.get("manifest_hash"), reviewer.strip(), json.dumps(payload, sort_keys=True), int(locked), now,
        ),
    )
    conn.commit()
    conn.close()


class Handler(BaseHTTPRequestHandler):
    queue_path = QUEUE_PATH
    db_path = DB_PATH

    def log_message(self, format, *args):
        return

    def do_GET(self):
        queue = json.loads(Path(self.queue_path).read_text()) if Path(self.queue_path).is_file() else []
        query = parse_qs(urlparse(self.path).query)
        index = int(query.get("i", ["0"])[0])
        if not queue:
            body = "<html><body><p>Diagnostic queue is empty.</p></body></html>"
        else:
            item = queue[max(0, min(index, len(queue) - 1))]
            body = (
                "<html><body><h1>V12.3 diagnostic review</h1>"
                f"<p>{escape_for_review(item.get('issuer_id',''))} | {escape_for_review(item.get('accession_number',''))}</p>"
                f"<p><a href='{escape_for_review(item.get('sec_link',''))}'>Official SEC source</a></p>"
                f"<div>{escape_for_review(item.get('source_excerpt',''))}</div>"
                f"<div>{escape_for_review(item.get('neighbor_rows',''))}</div>"
                "<form method='post'><input name='reviewer' required>"
                f"<input type='hidden' name='index' value='{index}'>"
                "<input name='human_classification'><input name='human_low'><input name='human_high'>"
                "<input name='human_period'><input name='human_notes'>"
                "<button name='action' value='lock'>Save and lock</button></form>"
                "<p>Parser predictions are hidden.</p></body></html>"
            )
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        form = parse_qs(self.rfile.read(length).decode())
        queue = json.loads(Path(self.queue_path).read_text())
        index = int(form.get("index", ["0"])[0])
        item = queue[index]
        payload = {key: values[0] for key, values in form.items()}
        save_label(item, form.get("reviewer", [""])[0], payload, True, self.db_path)
        self.send_response(303)
        self.send_header("Location", f"/?i={index}")
        self.end_headers()


def serve(host="127.0.0.1", port=8123, handler=Handler):
    if host != "127.0.0.1":
        raise ValueError("localhost only")
    server = ThreadingHTTPServer((host, port), handler)
    print(f"diagnostic review http://{host}:{port}/?i=0", flush=True)
    server.serve_forever()
