"""Self-contained forward paper dashboard."""

from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd

from src.event_alpha_final.config import OUT_DIR
from src.event_alpha_final.metrics import rolling_sharpe

DASHBOARD_PATH = OUT_DIR / "dashboard.html"


def _fmt(value, pct=False, digits=3):
    if value in (None, "INSUFFICIENT_HISTORY"):
        return "INSUFFICIENT_HISTORY"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return html.escape(str(value))
    if pct:
        return f"{number:.2%}"
    return f"{number:.{digits}f}"


def _svg_line(series, width=640, height=180, color="#5ee0a0"):
    values = [float(v) for v in series if pd.notna(v)]
    if len(values) < 2:
        return '<div class="empty">INSUFFICIENT_HISTORY</div>'
    lo, hi = min(values), max(values)
    span = hi - lo if hi > lo else 1.0
    pts = []
    for i, value in enumerate(values):
        x = 8 + (width - 16) * i / (len(values) - 1)
        y = height - 8 - (height - 16) * (value - lo) / span
        pts.append(f"{x:.1f},{y:.1f}")
    return f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}"><polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(pts)}"/></svg>'


def _table(headers, rows):
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = []
    for row in rows:
        body.append("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>")
    if not body:
        body.append(f'<tr><td colspan="{len(headers)}">None</td></tr>')
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def write_dashboard(snapshot: dict, path: Path | None = None) -> Path:
    path = Path(path) if path else DASHBOARD_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    metrics = snapshot.get("metrics", {})
    nav = snapshot.get("nav_history", pd.DataFrame())
    status = snapshot.get("status", "WAITING_FOR_MARKET")
    alerts = snapshot.get("alerts", [])
    hist = {
        "Net Sharpe": ("1.522", _fmt(metrics.get("net_sharpe"))),
        "Excess Sharpe": ("1.079", _fmt(metrics.get("excess_sharpe"))),
        "CAGR": ("8.34%", _fmt(metrics.get("annualized_return"), pct=True) if metrics.get("annualized_return") != "INSUFFICIENT_HISTORY" else "INSUFFICIENT_HISTORY"),
        "Max DD": ("-6.36%", _fmt(metrics.get("max_drawdown"), pct=True)),
        "Entries/week": ("1.981", _fmt(metrics.get("entries_per_week"))),
    }
    nav_chart = _svg_line(nav["closing_nav"]) if isinstance(nav, pd.DataFrame) and not nav.empty else '<div class="empty">INSUFFICIENT_HISTORY</div>'
    dd_chart = _svg_line(nav["drawdown"], color="#f07178") if isinstance(nav, pd.DataFrame) and not nav.empty else '<div class="empty">INSUFFICIENT_HISTORY</div>'
    sharpe_chart = '<div class="empty">INSUFFICIENT_HISTORY</div>'
    if isinstance(nav, pd.DataFrame) and len(nav) >= 63:
        sharpe_chart = _svg_line(rolling_sharpe(nav["net_return"]), color="#7aa2f7")
    cash_chart = _svg_line(nav["cash"], color="#e0af68") if isinstance(nav, pd.DataFrame) and not nav.empty else '<div class="empty">INSUFFICIENT_HISTORY</div>'
    fee_chart = _svg_line(nav["fees"].cumsum(), color="#f07178") if isinstance(nav, pd.DataFrame) and not nav.empty else '<div class="empty">INSUFFICIENT_HISTORY</div>'
    int_chart = _svg_line(nav["interest"].cumsum(), color="#5ee0a0") if isinstance(nav, pd.DataFrame) and not nav.empty else '<div class="empty">INSUFFICIENT_HISTORY</div>'
    exp_chart = '<div class="empty">INSUFFICIENT_HISTORY</div>'
    if isinstance(nav, pd.DataFrame) and not nav.empty:
        exp_chart = _svg_line(nav["equity_value"] / nav["closing_nav"], color="#7aa2f7")

    pos_rows = snapshot.get("positions", [])
    order_rows = snapshot.get("pending_orders", [])
    fill_rows = snapshot.get("recent_fills", [])
    health = snapshot.get("health", {})
    signals = snapshot.get("signals", {})

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>EVENT ALPHA V9.0 FINAL</title>
<style>
body {{ margin:0; background:#0b1220; color:#d7e0ea; font-family: ui-sans-serif, system-ui, sans-serif; }}
header {{ padding:24px 20px 8px; }}
h1 {{ margin:0; letter-spacing:.12em; font-size:22px; }}
h2 {{ font-size:14px; letter-spacing:.08em; color:#9fb0c3; }}
.sub {{ color:#8aa0b8; margin-top:6px; }}
.status {{ display:inline-block; margin-top:10px; padding:4px 10px; border:1px solid #31445c; color:#e0af68; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; padding:16px 20px; }}
.card {{ background:#121a2b; border:1px solid #223149; padding:12px; }}
.card .k {{ color:#8aa0b8; font-size:12px; }}
.card .v {{ font-size:20px; margin-top:6px; }}
.pos {{ color:#5ee0a0; }}
.neg {{ color:#f07178; }}
section {{ padding:8px 20px 18px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; }}
th,td {{ border-bottom:1px solid #223149; padding:6px 8px; text-align:left; }}
.empty {{ color:#8aa0b8; padding:24px 0; }}
.note {{ color:#8aa0b8; font-size:12px; }}
.warn {{ color:#e0af68; }}
</style>
</head>
<body>
<header>
  <h1>EVENT ALPHA</h1>
  <div class="sub">V9.0 FINAL · FORWARD PAPER TRADING</div>
  <div class="status">{html.escape(str(status))}</div>
</header>
<div class="grid">
  <div class="card"><div class="k">Account NAV</div><div class="v">{_fmt(metrics.get("nav"), digits=2)}</div></div>
  <div class="card"><div class="k">Starting capital</div><div class="v">100000.00</div></div>
  <div class="card"><div class="k">Total return</div><div class="v">{_fmt(metrics.get("total_return"), pct=True)}</div></div>
  <div class="card"><div class="k">Daily P&amp;L</div><div class="v">{_fmt(metrics.get("daily_pnl"), digits=2)}</div></div>
  <div class="card"><div class="k">Net Sharpe</div><div class="v">{_fmt(metrics.get("net_sharpe"))}</div></div>
  <div class="card"><div class="k">Excess Sharpe</div><div class="v">{_fmt(metrics.get("excess_sharpe"))}</div></div>
  <div class="card"><div class="k">Annualized return</div><div class="v">{_fmt(metrics.get("annualized_return"), pct=True) if metrics.get("annualized_return") != "INSUFFICIENT_HISTORY" else "INSUFFICIENT_HISTORY"}</div></div>
  <div class="card"><div class="k">Maximum drawdown</div><div class="v">{_fmt(metrics.get("max_drawdown"), pct=True)}</div></div>
  <div class="card"><div class="k">Current drawdown</div><div class="v">{_fmt(metrics.get("current_drawdown"), pct=True)}</div></div>
  <div class="card"><div class="k">Annualized volatility</div><div class="v">{_fmt(metrics.get("annual_vol"), pct=True) if metrics.get("annual_vol") != "INSUFFICIENT_HISTORY" else "INSUFFICIENT_HISTORY"}</div></div>
  <div class="card"><div class="k">Equity entries/week</div><div class="v">{_fmt(metrics.get("entries_per_week"))}</div></div>
  <div class="card"><div class="k">Available cash</div><div class="v">{_fmt(snapshot.get("cash"), digits=2)}</div></div>
</div>
<section><h2>FORWARD NAV</h2>{nav_chart}<div class="note">Forward paper NAV only. Historical V9_0 is not plotted as live performance.</div></section>
<section><h2>DRAWDOWN HISTORY</h2>{dd_chart}</section>
<section><h2>ROLLING 63-SESSION SHARPE</h2>{sharpe_chart}</section>
<section><h2>EQUITY EXPOSURE</h2>{exp_chart}</section>
<section><h2>PHYSICAL CASH</h2>{cash_chart}</section>
<section><h2>CUMULATIVE TRANSACTION COSTS</h2>{fee_chart}</section>
<section><h2>CUMULATIVE CASH INTEREST</h2>{int_chart}</section>
<section><h2>OPEN POSITIONS</h2>{_table(["Ticker","Sleeve","Shares","Mark","Value","Weight"], pos_rows)}</section>
<section><h2>PENDING ORDERS</h2>{_table(["Ticker","Action","Decision","Eligible","Target","Reason"], order_rows)}</section>
<section><h2>RECENT TRADES</h2>{_table(["Session","Ticker","Shares","Price","Notional","Fee"], fill_rows)}</section>
<section><h2>SIGNAL MONITOR</h2>
<p>Form 4 candidates: {html.escape(str(signals.get("s1", 0)))}</p>
<p>Earnings candidates: {html.escape(str(signals.get("s2", 0)))}</p>
<p>Momentum candidates: {html.escape(str(signals.get("s4", 0)))}</p>
<p>Rejected / cold-start skipped: {html.escape(str(signals.get("skipped", 0)))}</p>
</section>
<section><h2>DATA HEALTH</h2>
<p>Last successful run: {html.escape(str(health.get("last_run", "n/a")))}</p>
<p>Last market-data update: {html.escape(str(health.get("last_price_session", "n/a")))}</p>
<p>Last SEC update: {html.escape(str(health.get("last_sec_update", "n/a")))}</p>
<p>Latest Treasury rate date: {html.escape(str(health.get("latest_treasury_rate_date", "n/a")))}</p>
<p>Last settled session: {html.escape(str(health.get("last_settled_session", "n/a")))}</p>
<p>Next scheduled run: {html.escape(str(health.get("next_run", "n/a")))}</p>
<p>Data quality: {html.escape(str(health.get("data_quality", "SURVIVOR_UNIVERSE")))}</p>
<p>Reconciliation: {html.escape(str(health.get("reconciliation", "n/a")))}</p>
</section>
<section><h2>HISTORICAL BENCHMARK VERSUS FORWARD PAPER</h2>
{_table(["Metric","V9_0 Historical","Forward Paper"], [(k,a,b) for k,(a,b) in hist.items()])}
<p class="note">Historical figures are retrospective survivor-universe research results. They are not forward paper performance and not guaranteed future returns. Original V9 gate verdict: FAIL. Owner decision: OWNER_SELECTED_FOR_FORWARD_PAPER, CAGR_SHORTFALL_ACCEPTED, REAL_CAPITAL_NOT_AUTHORIZED.</p>
</section>
<section><h2>ALERTS</h2>
<p class="warn">{html.escape(json.dumps(alerts) if alerts else "None")}</p>
</section>
</body></html>
"""
    path.write_text(page, encoding="utf-8")
    return path
