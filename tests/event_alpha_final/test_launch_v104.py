"""22 focused operational launch verification tests for Event Alpha V9.0 Final v1.0.4."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from deploy.event_alpha_final.build_bundle import verify_isolated_startup
from deploy.event_alpha_final.handler import ALLOWED_PHASES, generate_run_id, handler, validate_phase
from deploy.event_alpha_final.persist import (
    ConditionalWriteConflictError,
    MissingSnapshotError,
    S3StateStore,
    seed_initial_snapshot,
)
from src.event_alpha_final.config import ACCOUNT_ID, CCFA_DB, config_hash, load_config
from src.event_alpha_final.decisions import persist_versioned_decision
from src.event_alpha_final.ledger import connect_database, record_execution_adjustment
from src.event_alpha_final.provenance import ExecutionProvenance, validate_execution_timing
from src.event_alpha_final.runner import phase_refresh_decision, refresh_pending_execution_targets
from src.event_alpha_final.targets import compare_volatility_scales, independent_causal_scale_series

ROOT = Path(__file__).resolve().parents[2]


class _ClientError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.response = {"Error": {"Code": code, "Message": message or code}}


class MockS3Client:
    """In-memory S3 mock supporting conditional IfMatch / IfNoneMatch writes."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str, dict]] = {}
        self.seq = 0

    def _next_etag(self) -> str:
        self.seq += 1
        return f'"etag-{self.seq}"'

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs) -> dict:
        k = f"{Bucket}/{Key}"
        if_none = kwargs.get("IfNoneMatch")
        if_match = kwargs.get("IfMatch")
        if if_none == "*" and k in self.objects:
            raise _ClientError("PreconditionFailed", f"{k} already exists")
        if if_match is not None:
            if k not in self.objects:
                raise _ClientError("PreconditionFailed", f"{k} missing")
            cur_etag = self.objects[k][1]
            if cur_etag.strip('"') != str(if_match).strip('"'):
                raise _ClientError("PreconditionFailed", f"ETag mismatch: {cur_etag} != {if_match}")
        etag = self._next_etag()
        self.objects[k] = (bytes(Body), etag, dict(kwargs.get("Metadata") or {}))
        return {"ETag": etag}

    def get_object(self, Bucket: str, Key: str) -> dict:
        k = f"{Bucket}/{Key}"
        if k not in self.objects:
            raise _ClientError("NoSuchKey", k)
        data, etag, meta = self.objects[k]
        return {"Body": io.BytesIO(data), "ETag": etag, "Metadata": meta}

    def delete_object(self, Bucket: str, Key: str) -> dict:
        self.objects.pop(f"{Bucket}/{Key}", None)
        return {}


def _seed_account(db_path: Path, activation_utc: str = "2026-12-25T09:02:18+00:00", blocked: bool = True) -> None:
    cfg = load_config()
    ch = config_hash(cfg)
    conn = connect_database(db_path)
    try:
        conn.execute(
            "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
            (ACCOUNT_ID, "1.0.0", ch, activation_utc, 100000.0, 100000.0, None, "WAITING_FOR_MARKET"),
        )
        if blocked:
            conn.execute(
                "INSERT INTO decisions(decision_id, decision_session, execution_session, generated_utc, config_hash, input_hash, target_json, diagnostics_json) VALUES (?,?,?,?,?,?,?,?)",
                ("old-dec", "2026-12-24", "2026-12-28", "2026-12-25T09:18:27+00:00", ch, "old-in", json.dumps({"DBC": 0.1412, "UUP": 0.4489}), "{}"),
            )
            conn.execute(
                "INSERT INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("old-dbc", "old-dec", "DBC", "ETF", "TARGET", 0.1412, "2026-12-28", "BLOCKED_AUDIT", "2026-12-25T09:18:27+00:00", "audit"),
            )
            conn.execute(
                "INSERT INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("old-uup", "old-dec", "UUP", "ETF", "TARGET", 0.4489, "2026-12-28", "BLOCKED_AUDIT", "2026-12-25T09:18:27+00:00", "audit"),
            )
        conn.commit()
    finally:
        conn.close()


# 1. No post-open information in pre-open decisions
def test_01_no_post_open_info_in_preopen_decisions():
    ok = ExecutionProvenance(
        decision_utc=datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc),
        latest_input_utc=datetime(2026, 12, 24, 21, 0, tzinfo=timezone.utc),
        intended_open_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        fill_price_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        execution_mode="PREOPEN_FIXED",
    )
    assert validate_execution_timing(ok) is True
    bad = ExecutionProvenance(
        decision_utc=datetime(2026, 12, 28, 14, 31, tzinfo=timezone.utc),
        latest_input_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        intended_open_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        fill_price_utc=datetime(2026, 12, 28, 14, 35, tzinfo=timezone.utc),
        execution_mode="PREOPEN_FIXED",
    )
    with pytest.raises(ValueError, match="Missed opening cutoff"):
        validate_execution_timing(bad)


# 2. Independent causal volatility scale (>= 30 sessions)
def test_02_independent_causal_volatility_scale():
    from scripts.event_alpha.run_v5_alpha import _replay_long
    from src.event_alpha.config import EventAlphaConfig
    from src.event_alpha_v7.benchmark import load_inputs
    from src.event_alpha_final.signals import generate_equity_events

    bundle = load_inputs()
    gen = generate_equity_events(bundle, corrected=True)
    replay = _replay_long(gen["events"], bundle["panels"], EventAlphaConfig(), 0.08)
    cal = bundle["panels"]["open"].index
    recon = independent_causal_scale_series(gen["events"], bundle["panels"]["open"], cal, vol_target=0.08)
    comp = compare_volatility_scales(replay["replay"]["daily"]["scale"], recon, min_sessions=30)
    assert len(comp) >= 30
    assert (comp["diff_canon_vs_precomp"] <= 1e-9).all()
    assert not (comp["classification"] == "IMPLEMENTATION_DEFECT").any()


# 3. Immutable original target weights
def test_03_immutable_original_target_weights(tmp_path):
    db = tmp_path / "acct.sqlite"
    _seed_account(db)
    conn = connect_database(db)
    try:
        res = persist_versioned_decision(
            conn, decision_session="2026-12-24", execution_session="2026-12-28",
            config_hash=config_hash(load_config()), input_hash="ih1",
            targets={"DBC": 0.14, "UUP": 0.45}, diagnostics={}, reason="preopen",
            now=pd.Timestamp("2026-12-26T12:00:00-05:00"),
        )
        oid = res["orders"][0]["order_id"]
        orig_w = float(res["orders"][0]["target_weight"])
        adj_id, inserted = record_execution_adjustment(
            conn, order_id=oid, decision_id=res["decision_id"],
            original_target_weight=orig_w, executable_target_weight=orig_w + 0.02,
            observed_utc="2026-12-28T14:30:00+00:00",
            calculated_utc="2026-12-28T14:31:00+00:00",
            execution_eligible_after_utc="2026-12-29T14:30:00+00:00",
            input_hash="adj-hash-1", reason="POST_OPEN_SCALE_AUDIT_ONLY",
            created_utc="2026-12-28T14:31:00+00:00",
        )
        assert inserted is True and adj_id
        # Order row itself must remain strictly unchanged
        stored_w = conn.execute("SELECT target_weight FROM orders WHERE order_id=?", (oid,)).fetchone()[0]
        assert abs(float(stored_w) - orig_w) < 1e-12
    finally:
        conn.close()


# 4. Post-open adjustment timestamps
def test_04_post_open_adjustment_timestamps():
    ok = ExecutionProvenance(
        decision_utc=datetime(2026, 12, 28, 14, 31, tzinfo=timezone.utc),
        latest_input_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        intended_open_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        fill_price_utc=datetime(2026, 12, 29, 14, 30, tzinfo=timezone.utc),
        execution_mode="POST_OPEN",
    )
    assert validate_execution_timing(ok) is True
    bad = ExecutionProvenance(
        decision_utc=datetime(2026, 12, 28, 14, 31, tzinfo=timezone.utc),
        latest_input_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        intended_open_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        fill_price_utc=datetime(2026, 12, 28, 14, 31, tzinfo=timezone.utc),
        execution_mode="POST_OPEN",
    )
    with pytest.raises(ValueError, match="later price"):
        validate_execution_timing(bad)


# 5. No retroactive fills
def test_05_no_retroactive_fills():
    bad = ExecutionProvenance(
        decision_utc=datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc),
        latest_input_utc=datetime(2026, 12, 24, 21, 0, tzinfo=timezone.utc),
        intended_open_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        fill_price_utc=datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc),
        execution_mode="PREOPEN_FIXED",
    )
    with pytest.raises(ValueError, match="Retroactive fill prohibited"):
        validate_execution_timing(bad)


# 6 & 7. Manual refresh respects readiness and blocks on stale/blocked data
def test_06_07_manual_refresh_respects_readiness_and_stale_blocks(tmp_path):
    db = tmp_path / "acct.sqlite"
    _seed_account(db)
    blocked_status = {"prices": {"status": "DATA_BLOCKED"}, "rates": {"status": "OK"}, "filings": {"status": "OK"}, "status": "DATA_BLOCKED"}
    with pytest.raises(RuntimeError, match="DATA_BLOCKED"):
        phase_refresh_decision(db_path=db, data_status=blocked_status)
    stale_rates = {"prices": {"status": "OK"}, "rates": {"status": "DATA_BLOCKED"}, "filings": {"status": "OK"}, "status": "OK"}
    with pytest.raises(RuntimeError, match="DATA_BLOCKED"):
        phase_refresh_decision(db_path=db, data_status=stale_rates)
    # Explicit stale market date check: passing a far-future decision_now must block stale market data
    ok_status = {"prices": {"status": "OK"}, "rates": {"status": "OK"}, "filings": {"status": "OK"}, "status": "OK"}
    with pytest.raises(RuntimeError, match="DATA_BLOCKED: stale market data"):
        phase_refresh_decision(db_path=db, data_status=ok_status, now=datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc))


# 8. Blocked orders remain immutable
def test_08_blocked_orders_remain_immutable(tmp_path):
    db = tmp_path / "acct.sqlite"
    _seed_account(db, blocked=True)
    conn = connect_database(db)
    try:
        with pytest.raises(ValueError, match="BLOCKED_AUDIT"):
            record_execution_adjustment(
                conn, order_id="old-dbc", decision_id="old-dec",
                original_target_weight=0.1412, executable_target_weight=0.20,
                observed_utc="2026-12-28T14:30:00+00:00",
                calculated_utc="2026-12-28T14:31:00+00:00",
                execution_eligible_after_utc="2026-12-29T14:30:00+00:00",
                input_hash="h1", reason="forbidden", created_utc="2026-12-28T14:31:00+00:00",
            )
        assert conn.execute("SELECT status FROM orders WHERE order_id='old-dbc'").fetchone()[0] == "BLOCKED_AUDIT"
    finally:
        conn.close()


# 9 & 10. Corrected order replacement is idempotent & single active decision
def test_09_10_idempotent_replacement_and_single_active_decision(tmp_path):
    db = tmp_path / "acct.sqlite"
    _seed_account(db, blocked=True)
    conn = connect_database(db)
    try:
        kw = dict(
            decision_session="2026-12-24", execution_session="2026-12-28",
            config_hash=config_hash(load_config()), input_hash="new-ih",
            targets={"DBC": 0.15, "UUP": 0.44}, diagnostics={}, reason="refresh",
            now=pd.Timestamp("2026-12-26T12:00:00-05:00"),
        )
        r1 = persist_versioned_decision(conn, **kw)
        r2 = persist_versioned_decision(conn, **kw)
        assert r1["idempotent"] is False
        assert r2["idempotent"] is True
        assert r1["decision_id"] == r2["decision_id"]
        assert conn.execute("SELECT COUNT(*) FROM decision_revisions WHERE status='ACTIVE'").fetchone()[0] == 1
        assert conn.execute("SELECT status FROM orders WHERE order_id='old-dbc'").fetchone()[0] == "BLOCKED_AUDIT"
    finally:
        conn.close()


# 11. AWS invocation-specific IDs
def test_11_aws_invocation_specific_ids():
    ctx1 = SimpleNamespace(aws_request_id="req-1111aaaa")
    ctx2 = SimpleNamespace(aws_request_id="req-2222bbbb")
    id1 = generate_run_id("daily", ctx1)
    id2 = generate_run_id("daily", ctx1)
    id3 = generate_run_id("daily", ctx2)
    assert id1 != id2
    assert id1 != id3


# 12. AWS invalid phases rejected
def test_12_aws_invalid_phases_rejected():
    for bad in ("initialize", "reproduce", "drop-db", "", None):
        with pytest.raises(ValueError):
            validate_phase({"phase": bad})
        res = handler({"phase": bad})
        assert res["ok"] is False
        assert res["status"] == "CONFIGURATION_MISMATCH"
    for good in ALLOWED_PHASES:
        assert validate_phase({"phase": good}) == good


# 13 & 14. Mocked S3 restoration and persistence
def test_13_14_mocked_s3_restore_and_persist(tmp_path):
    src_db = tmp_path / "seed.sqlite"
    _seed_account(src_db)
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    seeded = seed_initial_snapshot(store, src_db, run_id="seed-1")
    assert seeded["snapshot_key"].startswith("event-alpha-v9-final/snapshots/")

    run_db = tmp_path / "runtime.sqlite"
    res = handler(
        {"phase": "status"},
        context=SimpleNamespace(aws_request_id="test-req-1"),
        store=store,
        db_path=run_db,
        phase_executor=lambda p: 0,
        reconciler=lambda: {"status": "OK", "reconciled": True},
    )
    assert res["ok"] is True
    assert res["persisted_snapshot_key"] is not None
    assert res["persisted_sha256"] is not None


# 15. Conditional-write conflict
def test_15_conditional_write_conflict(tmp_path):
    src_db = tmp_path / "seed.sqlite"
    _seed_account(src_db)
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    seeded = seed_initial_snapshot(store, src_db, run_id="seed-1")
    # Advance pointer with valid ETag
    store.persist_verified_snapshot(src_db, run_id="run-2", prior_pointer_etag=seeded["etag"])
    # Stale ETag must fail
    with pytest.raises(ConditionalWriteConflictError):
        store.persist_verified_snapshot(src_db, run_id="run-3", prior_pointer_etag=seeded["etag"])


# 16. Missing remote snapshot
def test_16_missing_remote_snapshot(tmp_path):
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    with pytest.raises(MissingSnapshotError):
        store.restore_latest_snapshot(tmp_path / "out.sqlite", expected_account_id=ACCOUNT_ID)
    res = handler(
        {"phase": "status"},
        store=store,
        db_path=tmp_path / "out.sqlite",
        phase_executor=lambda p: 0,
    )
    assert res["ok"] is False
    assert res["status"] == "STALE_SNAPSHOT"


# 17. Existing account cannot be overwritten by seed
def test_17_existing_account_cannot_be_overwritten(tmp_path):
    src_db = tmp_path / "seed.sqlite"
    _seed_account(src_db)
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    seed_initial_snapshot(store, src_db, run_id="seed-1")
    with pytest.raises(ConditionalWriteConflictError):
        seed_initial_snapshot(store, src_db, run_id="seed-2")


# 18. Handler failure propagation
def test_18_handler_failure_propagation(tmp_path):
    src_db = tmp_path / "seed.sqlite"
    _seed_account(src_db)
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    seed_initial_snapshot(store, src_db, run_id="seed-1")
    res = handler(
        {"phase": "daily"},
        store=store,
        db_path=tmp_path / "r.sqlite",
        phase_executor=lambda p: 0,
        reconciler=lambda: {"status": "RECONCILIATION_FAILED", "reconciled": False},
    )
    assert res["ok"] is False
    assert res["status"] == "RECONCILIATION_FAILED"

    res2 = handler(
        {"phase": "daily"},
        store=store,
        db_path=tmp_path / "r2.sqlite",
        phase_executor=lambda p: (_ for _ in ()).throw(RuntimeError("DATA_BLOCKED")),
    )
    assert res2["ok"] is False
    assert res2["status"] == "EXECUTION_REPAIR_REQUIRED"


# 19 & 20. Release bundle contains corrected source & isolated runtime init
def test_19_20_release_bundle_and_isolated_runtime_init():
    archive = ROOT / "outputs" / "event_alpha_final" / "release_bundle_v104.tar.xz"
    manifest_p = ROOT / "outputs" / "event_alpha_final" / "release_bundle_v104.manifest.json"
    if not archive.exists():
        pytest.skip("Release bundle built in Step 4")
    manifest = json.loads(manifest_p.read_text())
    assert manifest["engine_version"] == "1.0.4"
    actual_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert actual_sha == manifest["bundle_sha256"]
    iso = verify_isolated_startup(archive)
    assert iso["ok"] is True
    assert iso["engine"] == "1.0.4"


# 21. Existing historical parity remains within tolerance
def test_21_historical_parity_within_tolerance():
    from src.event_alpha_final.reconciliation import run_parity
    p = run_parity()
    assert p["status"] == "PASS"


# 22. CCFA resources remain untouched
def test_22_ccfa_untouched():
    if not CCFA_DB.exists():
        pytest.skip("CCFA DB not present")
    before = hashlib.sha256(CCFA_DB.read_bytes()).hexdigest()
    load_config()
    store = S3StateStore(MockS3Client(), bucket="event-alpha-test")
    with pytest.raises(ValueError, match="CCFA"):
        from deploy.event_alpha_final.persist import assert_isolated
        assert_isolated("state/data/paper_trading.db")
    assert hashlib.sha256(CCFA_DB.read_bytes()).hexdigest() == before
    _ = store
