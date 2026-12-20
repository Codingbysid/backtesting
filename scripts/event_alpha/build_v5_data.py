"""Download and cache V5 universe prices, Form 4, and 8-K earnings timestamps."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import pyarrow.parquet as pq

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha_v5.sec import build_form4_purchases
from src.event_alpha_v5.universe import load_or_build_universe


def main() -> None:
    cfg = EventAlphaConfig()
    out = ROOT / "outputs" / "event_alpha_v5"
    out.mkdir(parents=True, exist_ok=True)
    universe, u_meta = load_or_build_universe(out / "universe_sp500.csv")
    print("universe", u_meta, flush=True)
    tickers = universe["ticker"].astype(str).tolist()
    ohlcv_path = out / "ohlcv_sp500_2016_2026.parquet"
    spy = pd.read_parquet(ohlcv_path, columns=["open_SPY", "close_SPY"])
    spy.index = pd.to_datetime(spy.index).tz_localize(None).normalize()
    calendar = spy.index[(spy["open_SPY"] > 0) & (spy["close_SPY"] > 0)].sort_values().unique()
    audit = {
        "n_sessions": int(len(calendar)),
        "start_date": str(pd.Timestamp(calendar.min()).date()),
        "end_date": str(pd.Timestamp(calendar.max()).date()),
        "cache": str(ohlcv_path),
    }
    print("ohlcv", audit, flush=True)
    cik_overrides = {
        str(r.ticker): int(r.cik)
        for r in universe.itertuples(index=False)
        if str(r.cik) not in {"", "<NA>", "nan"} and pd_notna(r.cik)
    }
    purchases, fmeta = build_form4_purchases(
        tickers,
        calendar,
        cfg,
        cik_overrides=cik_overrides,
        zip_dir=out / "sec_zips",
        cache_path=out / "sec_form4_purchases.parquet",
        submissions_dir=out / "sec_submissions",
        force_refresh=False,
    )
    print("form4", fmeta, flush=True)
    (out / "data_manifest.json").write_text(
        json.dumps({"universe": u_meta, "ohlcv": audit, "form4": fmeta}, indent=2, default=str),
        encoding="utf-8",
    )
    print("purchases", len(purchases), flush=True)


def pd_notna(v) -> bool:
    import pandas as pd

    return bool(pd.notna(v))


if __name__ == "__main__":
    main()
