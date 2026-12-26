"""Decision input snapshot fingerprints. Wall-clock timestamps are excluded."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path

import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE
from src.event_alpha_final.config import LIVE_DIR, config_hash, load_config
from src.event_alpha_final.decisions import ENGINE_VERSION, stable_hash
from src.event_alpha_v8.etf import ORIGINAL_ETFS

CANONICAL_REPLAY = "CANONICAL_REPLAY"
FORWARD_PAPER = "FORWARD_PAPER"


@dataclass(frozen=True)
class ExecutionProvenance:
    decision_utc: datetime
    latest_input_utc: datetime
    intended_open_utc: datetime
    fill_price_utc: datetime
    execution_mode: str


def validate_execution_timing(record: ExecutionProvenance) -> bool:
    timestamps = (
        record.decision_utc,
        record.latest_input_utc,
        record.intended_open_utc,
        record.fill_price_utc,
    )

    if any(t.tzinfo is None for t in timestamps):
        raise ValueError("Timezone-aware timestamps required")

    if record.latest_input_utc > record.decision_utc:
        raise ValueError("Future information detected")

    if record.decision_utc > record.fill_price_utc:
        raise ValueError("Retroactive fill prohibited")

    if record.execution_mode == "PREOPEN_FIXED":
        if record.decision_utc >= record.intended_open_utc:
            raise ValueError("Missed opening cutoff")

    if record.execution_mode == "POST_OPEN":
        if record.fill_price_utc <= record.decision_utc:
            raise ValueError("Post-open decision requires a later price")

    return True


def build_preopen_provenance(
    decision_utc: datetime,
    latest_input_utc: datetime,
    execution_session: str,
) -> ExecutionProvenance:
    """Build and validate PREOPEN_FIXED provenance for forward paper decisions."""
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")
    utc = ZoneInfo("UTC")
    intended_open = (
        datetime.fromisoformat(f"{execution_session}T09:30:00")
        .replace(tzinfo=et)
        .astimezone(utc)
    )
    record = ExecutionProvenance(
        decision_utc=decision_utc.astimezone(utc) if decision_utc.tzinfo else decision_utc,
        latest_input_utc=latest_input_utc.astimezone(utc) if latest_input_utc.tzinfo else latest_input_utc,
        intended_open_utc=intended_open,
        fill_price_utc=intended_open,
        execution_mode="PREOPEN_FIXED",
    )
    validate_execution_timing(record)
    return record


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
