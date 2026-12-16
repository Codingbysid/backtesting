# CCFA Forward Shadow Setup (`CCFA_SHADOW_SETUP.md`)

## 1. Architecture & Isolation Guarantees

- **Disabled by Default:** Configured in `outputs/ccfa_shadow/shadow_config.json` with `"enabled": false` and `"mode": "SHADOW_DISABLED"`. Default `python3 scripts/run_ccfa_shadow.py` verifies the guard and exits immediately without mutating any state.
- **Zero Impact on V1 / AWS:** Live V1 (`scripts/paper_trade_us_gulf.py`, `data/paper_trading.db`, `reports/paper_status.md`) and AWS (`infra/paper/`, `scripts/aws_paper_handler.py`, S3, Lambda, EventBridge) remain completely untouched. `V1_production` comparison is tracked inside an isolated benchmark DB (`outputs/ccfa_shadow/shadow_v1_benchmark.sqlite`).
- **Frozen Research Parameters:** No parameter tuning; exact validated definitions from `src/ccfa_v3/` are preserved.

| Shadow Account | Isolated SQLite DB | Initial Capital | Frozen Strategy Definition |
| --- | --- | ---: | --- |
| `P4_80_20_basket_rv` | `outputs/ccfa_shadow/shadow_p4_80_20_basket_rv.sqlite` | \$100,000.00 | `cap_portfolio(0.80 * basket + 0.20 * nested_rv)` |
| `P6_70_30_mod_rv` | `outputs/ccfa_shadow/shadow_p6_70_30_mod_rv.sqlite` | \$100,000.00 | `cap_portfolio(0.70 * moderate_h3 + 0.30 * nested_rv)` |
| `V1_production` (Benchmark) | `outputs/ccfa_shadow/shadow_v1_benchmark.sqlite` | \$100,000.00 | `A_production` (`News >= 2.0, Hold=5; Friction Priority`) |

---

## 2. Execution, Accounting & Causality Controls

1. **No Historical Profit Backfilling:** Each database locks `forward_start_date` inside `shadow_meta`. Re-running with an earlier start date raises a `ValueError`.
2. **Point-in-Time Pair Selection:** `nested_select_pair()` ranks `DEFAULT_PAIRS` strictly over `[0 : start - 10]` inner purged CV folds at `1.5x` costs and logs every block into `pair_selection_log`.
3. **Next-Open Execution:** Decision generated at close `t` fills strictly at `open[t+1]` and realizes `open[t+2] / open[t+1] - 1`.
4. **Transaction Costs & Short Borrow:** Tiered slippage (`5 bps` ETFs; `25/30/40 bps` tankers by lagged 20d ADV) plus annualized borrow carry (`50 bps/yr` ETF shorts, `200 bps/yr` stock shorts scaled by calendar days `/ 365`).
5. **Idempotent Execution & Persistent Decision Snapshots:** Re-running the same date inserts missing snapshots cleanly (`INSERT OR IGNORE`) without duplicating fills (`exec_id` PK) or double-settling NAV (`date` PK).

---

## 3. Dry-Run Verification & Dashboard

- **Dashboard:** [outputs/ccfa_shadow/shadow_dashboard.html](../../outputs/ccfa_shadow/shadow_dashboard.html)
- **Dry-Run Output (`2026-10-02` → `2026-12-11`, `50` identical forward bars, isolated dry-run DBs):**
  - `P4_80_20_basket_rv`: NAV **\$108,025.46** (`+8.03%`, Sharpe `3.054`, Max DD `-2.79%`, Fees `112.22 bps`, Borrow `1.25 bps`, `39` fills)
  - `P6_70_30_mod_rv`: NAV **\$106,532.33** (`+6.53%`, Sharpe `2.956`, Max DD `-2.48%`, Fees `134.33 bps`, Borrow `1.32 bps`, `32` fills)
  - `V1_production`: NAV **\$110,279.82** (`+10.28%`, Sharpe `3.075`, Max DD `-3.43%`, Fees `110.00 bps`, Borrow `1.03 bps`, `12` fills)
- **Unit Tests:** `pytest tests/test_ccfa_shadow.py -v` passed **2/2**.
