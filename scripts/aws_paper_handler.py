"""AWS Lambda entry for the US Gulf paper account.

The function downloads the book, the price cache, and the OSINT panel from S3,
runs one paper cycle, and writes the updated files back. EventBridge calls it
at 21:35 UTC on weekdays, after the US cash close in both EST and EDT.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

import scripts.paper_trade_us_gulf as pt

WORK_DIR = Path("/tmp/paper")
REQUIRED = ("outputs/osint_us_gulf_5y.parquet",)
STATE_FILES = (
    "data/paper_trading.db",
    "data/market_ohlcv_gulf.csv",
    "outputs/osint_us_gulf_5y.parquet",
    "logs/paper_daily_nav.csv",
    "logs/paper_executions.csv",
    "logs/paper_daily_signals.csv",
    "reports/paper_status.md",
)


def _bucket() -> str:
    bucket = os.environ.get("PAPER_BUCKET", "").strip()
    if not bucket:
        raise RuntimeError("PAPER_BUCKET is not set.")
    return bucket


def _prefix() -> str:
    return os.environ.get("PAPER_PREFIX", "state").strip().strip("/")


def _key(relative: str) -> str:
    return f"{_prefix()}/{relative}"


def _download(s3, bucket: str, relative: str, dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        s3.download_file(bucket, _key(relative), str(dest))
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise
    return True


def _prepare_workdir(s3, bucket: str) -> None:
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    for folder in ("data", "outputs", "logs", "reports"):
        (WORK_DIR / folder).mkdir(parents=True, exist_ok=True)

    found = {name: _download(s3, bucket, name, WORK_DIR / name) for name in STATE_FILES}
    missing = [name for name in REQUIRED if not found.get(name)]
    if missing:
        raise RuntimeError(
            "Required paper state is missing from S3: " + ", ".join(missing)
        )


def _point_paths() -> None:
    pt.DB_PATH = WORK_DIR / "data" / "paper_trading.db"
    pt.MARKET_CACHE_CSV = WORK_DIR / "data" / "market_ohlcv_gulf.csv"
    pt.BUOY_INPUT_PATH = WORK_DIR / "data" / "us_gulf_buoy_daily.parquet"
    pt.NEWS_INPUT_PATH = WORK_DIR / "data" / "us_gulf_news_daily.parquet"
    pt.LOG_DIR = WORK_DIR / "logs"
    pt.STATUS_MD = WORK_DIR / "reports" / "paper_status.md"
    os.chdir(WORK_DIR)


def _upload(s3, bucket: str) -> list[str]:
    uploaded = []
    for relative in STATE_FILES:
        path = WORK_DIR / relative
        if not path.exists() or path.stat().st_size == 0:
            continue
        s3.upload_file(str(path), bucket, _key(relative))
        uploaded.append(relative)
    return uploaded


def handler(event, context):
    del event, context
    bucket = _bucket()
    s3 = boto3.client("s3")
    _prepare_workdir(s3, bucket)
    _point_paths()
    with sqlite3.connect(pt.DB_PATH) as conn:
        pt.init_db(conn)
        pt.run_cycle(conn)
    uploaded = _upload(s3, bucket)
    status = pt.STATUS_MD.read_text() if pt.STATUS_MD.exists() else ""
    print(status)
    return {"ok": True, "uploaded": uploaded, "status": status[:3500]}
