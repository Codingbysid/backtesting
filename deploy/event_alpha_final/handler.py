"""AWS entry point for the isolated Event Alpha V9.0 paper job. Not deployed by this task."""

from src.event_alpha_final.config import ACCOUNT_ID, DB_PATH
from src.event_alpha_final.ledger import deterministic_id
from src.event_alpha_final.runner import account_snapshot, main


def run_phase(phase):
    return main(["--phase", phase])


def handler(event, context):
    phase = "daily"
    if isinstance(event, dict) and event.get("phase"):
        phase = str(event["phase"])
    run_id = deterministic_id("aws", phase, ACCOUNT_ID)
    try:
        run_phase(phase)
        snap = account_snapshot() if DB_PATH.exists() else {}
        return {
            "ok": True,
            "status": snap.get("status", "UNKNOWN"),
            "run_id": run_id,
            "phase": phase,
            "account_id": ACCOUNT_ID,
            "latest_session": (snap.get("signals") or {}).get("latest_session"),
            "last_settled_session": (snap.get("health") or {}).get("last_settled_session"),
            "nav": snap.get("nav"),
            "pending_orders": snap.get("pending_order_count"),
            "fills": len(snap.get("recent_fills") or []),
            "reconciliation_status": (snap.get("health") or {}).get("reconciliation"),
            "data_status": (snap.get("health") or {}).get("price_status"),
            "error_message": None,
            "real_money": False,
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": "EXECUTION_REPAIR_REQUIRED",
            "run_id": run_id,
            "phase": phase,
            "account_id": ACCOUNT_ID,
            "latest_session": None,
            "last_settled_session": None,
            "nav": None,
            "pending_orders": None,
            "fills": None,
            "reconciliation_status": "UNKNOWN",
            "data_status": "UNKNOWN",
            "error_message": str(exc),
            "real_money": False,
        }
