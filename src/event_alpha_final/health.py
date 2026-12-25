"""Monitoring alerts. These do not change portfolio behavior."""

from __future__ import annotations


def drawdown_alert(current_drawdown: float) -> str | None:
    magnitude = abs(min(float(current_drawdown), 0.0))
    if magnitude >= 0.15:
        return "CRITICAL_REVIEW_REQUIRED"
    if magnitude >= 0.10:
        return "HIGH_RISK_REVIEW"
    if magnitude >= 0.08:
        return "WARNING"
    return None


def collect_alerts(state: dict) -> list[dict]:
    alerts = []
    dd = drawdown_alert(state.get("current_drawdown", 0.0))
    if dd:
        alerts.append({"level": dd, "code": "DRAWDOWN", "detail": state.get("current_drawdown")})
    if float(state.get("gross_exposure", 0.0)) > 1.0 + 1e-8:
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "GROSS_EXPOSURE", "detail": state.get("gross_exposure")})
    if float(state.get("cash", 0.0)) < -1e-8:
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "NEGATIVE_CASH", "detail": state.get("cash")})
    if state.get("unmatched_positions"):
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "UNMATCHED_POSITIONS", "detail": True})
    if state.get("missing_opens"):
        alerts.append({"level": "HIGH_RISK_REVIEW", "code": "MISSING_OPENS", "detail": state.get("missing_opens")})
    if state.get("duplicate_orders"):
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "DUPLICATE_ORDERS", "detail": True})
    if state.get("stale_signals"):
        alerts.append({"level": "WARNING", "code": "STALE_SIGNALS", "detail": True})
    if state.get("bad_rate_timing"):
        alerts.append({"level": "HIGH_RISK_REVIEW", "code": "RATE_TIMING", "detail": True})
    if state.get("unreconciled_nav"):
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "NAV_RECONCILIATION", "detail": True})
    if state.get("config_mismatch"):
        alerts.append({"level": "CRITICAL_REVIEW_REQUIRED", "code": "CONFIG_HASH", "detail": True})
    if state.get("missing_sec"):
        alerts.append({"level": "WARNING", "code": "MISSING_SEC", "detail": True})
    return alerts


def blocks_new_risk(alerts: list[dict]) -> bool:
    blocking = {"NEGATIVE_CASH", "UNMATCHED_POSITIONS", "DUPLICATE_ORDERS", "NAV_RECONCILIATION", "CONFIG_HASH", "GROSS_EXPOSURE"}
    return any(item["code"] in blocking for item in alerts)
