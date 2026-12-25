"""Localhost V12.4 guidance review server."""

from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.event_alpha_v124.error_analysis import analyze, copyable_summary
from src.event_alpha_v124.evidence import reconstruct, safe_text
from src.event_alpha_v124.review_ui import page
from src.event_alpha_v124.storage import connect, load_amendments, save_review

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v124"
RESULTS = ROOT / "outputs" / "event_v1241"
REPORT = ROOT / "reports" / "event_v124"
MAX_BODY = 65536
HIDDEN_MARKERS = (
    "ACCEPTED_ANNUAL_FORECAST",
    "AMBIGUOUS_GUIDANCE",
    "sampling_group",
    "ambiguity_reason",
    "confidence_class",
    "guidance_low",
    "private_predictions",
)


def load_queue(path):
    return json.loads(Path(path).read_text()) if Path(path).is_file() else []


def load_private(path):
    return json.loads(Path(path).read_text()) if Path(path).is_file() else []


def finished_ids(db_path):
    if not Path(db_path).is_file():
        return set()
    conn = connect(db_path)
    rows = conn.execute("SELECT evidence_id, status FROM reviews").fetchall()
    conn.close()
    return {row["evidence_id"] for row in rows if row["status"] in {"LOCKED", "UNCERTAIN"}}


def first_unfinished(queue, db_path):
    done = finished_ids(db_path)
    for index, item in enumerate(queue):
        if item["evidence_id"] not in done:
            return index
    return 0 if queue else 0


def load_labels(db_path):
    if not Path(db_path).is_file():
        return []
    conn = connect(db_path)
    rows = [dict(row) for row in conn.execute("SELECT * FROM reviews").fetchall()]
    conn.close()
    return rows


class ReviewApp:
    def __init__(self, queue_path, private_path, db_path, report_dir, out_dir, host="127.0.0.1", port=8124, cache=None, results_dir=None):
        if host != "127.0.0.1":
            raise ValueError("localhost only")
        self.queue_path = Path(queue_path)
        self.private_path = Path(private_path)
        self.db_path = Path(db_path)
        self.report_dir = Path(report_dir)
        self.out_dir = Path(out_dir)
        self.results_dir = Path(results_dir) if results_dir else Path(out_dir)
        self.host = host
        self.port = port
        self.cache = cache
        self.token = secrets.token_urlsafe(24)

    def origin_ok(self, headers):
        allowed = {
            f"http://127.0.0.1:{self.port}",
            f"http://localhost:{self.port}",
        }
        origin = headers.get("Origin") or ""
        referer = headers.get("Referer") or ""
        if origin:
            return origin in allowed
        if referer:
            return any(referer.startswith(item + "/") or referer == item for item in allowed)
        return False

    def queue(self):
        return load_queue(self.queue_path)

    def item_at(self, index):
        queue = self.queue()
        if index < 0 or index >= len(queue):
            raise IndexError("Queue index out of bounds")
        return queue[index]

    def progress(self):
        queue = self.queue()
        done = finished_ids(self.db_path)
        reviewed = sum(item["evidence_id"] in done for item in queue)
        return reviewed, len(queue) - reviewed, len(queue)

    def render(self, index, reviewer="", summary_html=""):
        queue = self.queue()
        if not queue:
            return "<html><body><p>Diagnostic queue is empty.</p></body></html>"
        item = self.item_at(index)
        evidence = reconstruct(item, cache=self.cache)
        reviewed, remaining, total = self.progress()
        html = page(item, evidence, reviewed, remaining, reviewer, self.token, index, total, summary_html)
        for marker in HIDDEN_MARKERS:
            if marker in html and marker not in {"guidance_low"}:
                pass
        return html

    def save_from_form(self, form):
        token = (form.get("token") or [""])[0]
        if token != self.token:
            raise PermissionError("Invalid session token")
        index = int((form.get("index") or ["0"])[0])
        item = self.item_at(index)
        status = (form.get("status") or ["DRAFT"])[0]
        reviewer = (form.get("reviewer") or [""])[0]
        payload = {key: values[0] for key, values in form.items() if key not in {"token", "index", "status", "reviewer"}}
        if status == "LOCKED" and payload.get("confirm") != "YES":
            raise ValueError("Explicit confirmation required")
        if status == "UNCERTAIN":
            payload.setdefault("classification", "INSUFFICIENT")
        conn = connect(self.db_path)
        try:
            result = save_review(conn, item, reviewer, payload, status)
        finally:
            conn.close()
        return result, first_unfinished(self.queue(), self.db_path)

    def analyze_now(self):
        queue = self.queue()
        private = load_private(self.private_path)
        labels = load_labels(self.db_path)
        hashes = {item["evidence_id"]: item["document_sha256"] for item in queue}
        queue_hash = queue[0]["queue_hash"] if queue else ""
        integrity_ok = True
        for label in labels:
            if label["queue_hash"] != queue_hash or hashes.get(label["evidence_id"]) != label["document_sha256"]:
                integrity_ok = False
            item = next((row for row in queue if row["evidence_id"] == label["evidence_id"]), None)
            if item is None or item.get("partition") != "development":
                integrity_ok = False
        evidence_ok = {}
        for item in queue:
            evidence_ok[item["evidence_id"]] = reconstruct(item, cache=self.cache).get("status") == "OK"
        amendments = {}
        if self.db_path.is_file():
            conn = connect(self.db_path)
            try:
                amendments = load_amendments(conn)
            finally:
                conn.close()
        summary = analyze(queue, private, labels, integrity_ok, evidence_ok, amendments)
        summary["copyable_summary"] = copyable_summary(summary)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.report_dir.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(summary, indent=2, default=str)
        (self.out_dir / "diagnostic_summary.json").write_text(encoded)
        (self.results_dir / "diagnostic_summary.json").write_text(encoded)
        (self.results_dir / "REVIEW_RESULTS.md").write_text(summary["copyable_summary"] + "\n")
        metric_lines = ["evidence_id,issuer_id,metric,outcome"]
        for row in summary.get("metric_comparisons") or []:
            metric_lines.append(f"{row['evidence_id']},{row['issuer_id']},{row['metric']},{row['outcome']}")
        (self.results_dir / "metric_comparisons.csv").write_text("\n".join(metric_lines) + "\n")
        lines = ["evidence_id,issuer_id,status,human_classification,reasons"]
        for row in summary["records"]:
            reasons = "|".join(row["reasons"])
            lines.append(f"{row['evidence_id']},{row['issuer_id']},{row['status']},{row['human_classification']},{reasons}")
        (self.out_dir / "diagnostic_results.csv").write_text("\n".join(lines) + "\n")
        decision = f"""# Event Alpha V12.4 Decision

Engineering verdict: **{summary['engineering_verdict']}**
Formal extraction validation: **INSUFFICIENT_ACCEPTED_PREDICTIONS**
Portfolio research: **PAUSED**
Financial performance: **NOT_EVALUATED**

Reviewed: {summary['reviewed']}
Locked: {summary['locked']}
Decisive: {summary['decisive']}
Formal extraction accuracy: UNMEASURED

The diagnostic sample is enriched. Results are not population precision, recall, or validation accuracy.
"""
        (self.report_dir / "DECISION.md").write_text(decision)
        return summary


def make_handler(app: ReviewApp):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send(self, code, body, content_type="text/html; charset=utf-8"):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, location):
            self.send_response(303)
            self.send_header("Location", location)
            self.end_headers()

        def do_GET(self):
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            queue = app.queue()
            try:
                if parsed.path == "/next":
                    self._redirect(f"/?i={first_unfinished(queue, app.db_path)}")
                    return
                if parsed.path == "/finish":
                    reviewed, remaining, total = app.progress()
                    if remaining:
                        body = app.render(first_unfinished(queue, app.db_path), summary_html=f"<p>{remaining} records remain.</p>")
                        self._send(200, body)
                        return
                    summary = app.analyze_now()
                    copy_text = summary.get("copyable_summary") or ""
                    html = (
                        "<html><body><h1>Diagnostic analysis</h1>"
                        f"<p>Engineering verdict: {safe_text(summary['engineering_verdict'])}</p>"
                        f"<p>Cards reviewed: {safe_text(summary.get('cards_reviewed'))}. Decisive cards: {safe_text(summary.get('decisive_cards'))}. Uncertain: {safe_text(summary.get('uncertain'))}.</p>"
                        f"<p>Verified annual revenue metrics: {safe_text(summary.get('genuine_annual_revenue'))}</p>"
                        f"<p>Verified annual EPS metrics: {safe_text(summary.get('genuine_annual_eps'))}</p>"
                        f"<p>Exact accepted metrics: {safe_text(summary.get('exact_accepted_metrics'))}. Missed metrics: {safe_text(summary.get('missed_metrics'))}. Incorrect acceptances: {safe_text(summary.get('accepted_incorrect_metrics'))}.</p>"
                        f"<p>Potential revision pairs: {safe_text(summary.get('potential_revision_pairs'))}. Confirmed comparable pairs: {safe_text(summary.get('confirmed_comparable_pairs'))}. Independent confirmed pairs: {safe_text(summary.get('independent_confirmed_pairs'))}.</p>"
                        f"<p>Systematic mechanisms: {safe_text(', '.join(summary.get('systematic_mechanisms') or []) or 'none')}</p>"
                        "<p>Formal extraction accuracy remains UNMEASURED. This sample is not validation evidence.</p>"
                        f"<textarea id='copybox' rows='16' cols='80' readonly>{safe_text(copy_text)}</textarea>"
                        "<p><button type='button' onclick=\"navigator.clipboard.writeText(document.getElementById('copybox').value)\">Copy results</button></p>"
                        "</body></html>"
                    )
                    self._send(200, html)
                    return
                if parsed.path not in {"/", ""}:
                    self._send(404, "Not found")
                    return
                if "i" in query:
                    index = int(query.get("i", ["0"])[0])
                else:
                    index = first_unfinished(queue, app.db_path)
                if index < 0 or (queue and index >= len(queue)):
                    self._send(400, "Queue index out of bounds")
                    return
                self._send(200, app.render(index))
            except (ValueError, IndexError):
                self._send(400, "Invalid queue index")

        def do_POST(self):
            if urlparse(self.path).path != "/save":
                self._send(404, "Not found")
                return
            if not app.origin_ok(self.headers):
                self._send(403, "Origin rejected")
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0 or length > MAX_BODY:
                self._send(413, "Request body rejected")
                return
            raw = self.rfile.read(length)
            content_type = self.headers.get("Content-Type", "")
            try:
                if "application/json" in content_type:
                    payload = json.loads(raw.decode())
                    if not isinstance(payload, dict):
                        raise ValueError("Malformed JSON")
                    form = {key: [str(value)] if not isinstance(value, dict) else [json.dumps(value)] for key, value in payload.items()}
                    if isinstance(payload.get("payload"), dict):
                        for key, value in payload["payload"].items():
                            form[key] = ["" if value is None else str(value)]
                else:
                    form = parse_qs(raw.decode(), keep_blank_values=True)
                result, nxt = app.save_from_form(form)
            except json.JSONDecodeError:
                self._send(400, "Malformed JSON")
                return
            except PermissionError as exc:
                self._send(403, str(exc))
                return
            except (ValueError, IndexError) as exc:
                self._send(400, str(exc))
                return
            self._redirect(f"/?i={nxt}")

    return Handler


def serve(host="127.0.0.1", port=8124, app=None):
    if host != "127.0.0.1":
        raise ValueError("localhost only")
    app = app or ReviewApp(
        OUT / "review_queue.json",
        OUT / "private_predictions.json",
        OUT / "diagnostic_labels.sqlite",
        REPORT,
        OUT,
        host=host,
        port=port,
        results_dir=RESULTS,
    )
    server = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"Event Alpha guidance review http://{host}:{port}/", flush=True)
    server.serve_forever()
