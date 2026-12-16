"""
Shadow paper account for CCFA V2.

Writes only under outputs/ccfa_v2 and reports/ccfa_v2.
Does not open the production database and does not place an order.
Forward NAV starts empty on the day this is first run. It does not inherit V1 profits.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

PROD_DB = (ROOT / "data" / "paper_trading.db").resolve()
DB_PATH = (ROOT / "outputs" / "ccfa_v2" / "paper_v2.sqlite").resolve()
STATUS = ROOT / "reports" / "ccfa_v2" / "paper_status_v2.md"
PANEL = ROOT / "outputs" / "ccfa_v2" / "snapshot" / "osint_us_gulf_5y.parquet"


def _scores_from_snapshot() -> pd.DataFrame:
    if not PANEL.exists():
        raise SystemExit(f"No V2 snapshot at {PANEL}. Not falling through to the production book.")
    # The snapshot is the copied research panel. Scoring uses the same builder as the study.
    from scripts.run_ccfa_v2_research import load_inputs, paper_scores

    market, panel, _, _ = load_inputs()
    index = pd.to_datetime(market.index).tz_localize(None).normalize()
    return paper_scores(panel, index)


def latest_shadow_weights(scores: pd.DataFrame) -> pd.Series:
    """No V2 sleeve cleared costs, so the forward book stays flat."""
    del scores
    return pd.Series({"FRO": 0.0, "STNG": 0.0, "USO": 0.0})


def init_forward_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS forward_signals (
            signal_date TEXT PRIMARY KEY,
            recorded_at_utc TEXT NOT NULL,
            target_w_FRO REAL NOT NULL,
            target_w_STNG REAL NOT NULL,
            target_w_USO REAL NOT NULL,
            note TEXT NOT NULL
        )
        """
    )
    conn.commit()


def main() -> None:
    if DB_PATH == PROD_DB:
        raise SystemExit("Refusing to write the production database.")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    scores = _scores_from_snapshot()
    weights = latest_shadow_weights(scores)
    signal_date = pd.Timestamp(scores.index[-1]).strftime("%Y-%m-%d")
    note = (
        "No V2 sleeve cleared costs on the 2024-2026 sample, so this forward book stays flat. "
        "NAV is not backfilled from the V1 history. "
        f"Snapshot ends {signal_date}. This process did not call AWS."
    )
    with sqlite3.connect(DB_PATH) as conn:
        init_forward_db(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO forward_signals (
                signal_date, recorded_at_utc, target_w_FRO, target_w_STNG, target_w_USO, note
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                signal_date,
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                float(weights["FRO"]),
                float(weights["STNG"]),
                float(weights["USO"]),
                note,
            ),
        )
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM forward_signals").fetchone()[0]
    STATUS.write_text(
        "\n".join([
            "# CCFA V2 shadow paper",
            "",
            f"- Signal date in the research snapshot: `{signal_date}`",
            f"- Weights: FRO {weights['FRO']:+.2f}, STNG {weights['STNG']:+.2f}, USO {weights['USO']:+.2f}",
            f"- Forward rows stored: {count}",
            "- Production database was not opened.",
            "- No historical V1 profit was copied into this book.",
            "",
            note,
            "",
        ])
    )
    print(f"Shadow signal {signal_date} written to {DB_PATH}")


if __name__ == "__main__":
    main()
