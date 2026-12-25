"""Decision input snapshot fingerprints. Wall-clock timestamps are excluded."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE
from src.event_alpha_final.config import LIVE_DIR, config_hash, load_config
from src.event_alpha_final.decisions import ENGINE_VERSION, stable_hash
from src.event_alpha_v8.etf import ORIGINAL_ETFS


def file_sha256(path: Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def frame_fingerprint(frame) -> str:
    if frame is None:
        return stable_hash({"empty": True})
    if isinstance(frame, pd.DataFrame):
        payload = {
            "index": [str(pd.Timestamp(x).date()) if not isinstance(x, str) else x for x in frame.index.tolist()[-5:]],
            "columns": list(map(str, frame.columns[:20])),
            "shape": list(frame.shape),
            "tail": frame.tail(1).astype(str).to_dict(),
        }
        return stable_hash(payload)
    return stable_hash({"value": str(frame)})


def decision_input_hash(inputs, account, positions, events_state):
    live = LIVE_DIR
    payload = {
        "equity_prices": file_sha256(Path("outputs/event_alpha/ohlcv_2016_2026.parquet")),
        "equity_live": file_sha256(live / "prices" / "ohlcv_live.parquet"),
        "etf_prices": file_sha256(Path("outputs/event_v7/etf_ohlcv.parquet")),
        "form4": file_sha256(Path("outputs/event_alpha_v5/sec_form4_purchases.parquet")),
        "form4_live": file_sha256(live / "filings" / "form4_live.parquet"),
        "earnings": file_sha256(Path("outputs/event_alpha_v5/earnings_8k.parquet")),
        "earnings_live": file_sha256(live / "filings" / "earnings_live.parquet"),
        "rates": file_sha256(live / "manifests" / "rates.json"),
        "universe": list(EQUITY_UNIVERSE),
        "etfs": list(ORIGINAL_ETFS),
        "calendar_last": str(pd.Timestamp(inputs["calendar"][-1]).date()),
        "config_hash": config_hash(load_config()),
        "engine_version": ENGINE_VERSION,
        "cash": float(account["cash"]),
        "positions": positions,
        "events": events_state,
        "equity_returns": frame_fingerprint(inputs.get("equity_returns")),
    }
    return stable_hash(payload)
