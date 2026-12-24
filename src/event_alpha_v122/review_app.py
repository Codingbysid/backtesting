"""V12.2 offline review server. Does not read or write V12.1 labels."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.event_alpha_v121 import review_app as v121

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v122"
DB_PATH = OUT / "review_labels.sqlite"
QUEUE_PATH = OUT / "review_queue.json"
RECALL_PATH = OUT / "document_recall_queue.json"


def serve(host="127.0.0.1", port=8122):
    if host != "127.0.0.1":
        raise ValueError("Review server binds to localhost only")
    v121.DB_PATH = DB_PATH
    v121.QUEUE_PATH = QUEUE_PATH
    v121.RECALL_PATH = RECALL_PATH
    v121.OUT = OUT
    server = ThreadingHTTPServer((host, port), v121.Handler)
    print(f"review http://{host}:{port}/item?i=0", flush=True)
    server.serve_forever()


def queue_is_substitute(queue):
    return bool(queue) and all(item.get("queue_kind") != "ACCEPTED_VALIDATION" for item in queue)
