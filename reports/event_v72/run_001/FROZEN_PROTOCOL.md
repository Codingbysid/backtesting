# Event Alpha V7.2 — Frozen Correction Protocol

Frozen on 2026-12-21 before any corrected V7.2 performance was computed.

## Revision and branch

- Base branch: `research/event-alpha-v7-1-accounting`
- Base commit: `3ab02877464197fdab7fa082b8406976cd7770c9`
- Working branch: `research/event-alpha-v7-2-final-audit`
- Approved decision: `reports/event_v72/DECISION.md`
- V6, V7 and V7.1 source files and published reports stay unchanged.
- V7.1 is a read-only control.

## V7.1 source hashes

| File | SHA256 |
|---|---|
| `src/event_alpha_v71/__init__.py` | `d8c1778a307ad8ba8b56015402bad5bb645bc3120eb5c63fc62fe51bd5d43f4d` |
| `src/event_alpha_v71/accounting.py` | `523fef2e055c7da3ffe17f9261e9ef9083fbc19a635ebbcc02b9c7c4870fca23` |
| `src/event_alpha_v71/allocation.py` | `ca031299261a719a1e8609663bdf6e28ae119337c412dbdd31141b83f3ee5bb5` |
| `src/event_alpha_v71/attribution.py` | `f57fdb9f11c7c63ce7573c5db2e3c500cdc1d46238e362afa2f3a8af17c1de60` |
| `src/event_alpha_v71/cash.py` | `9b934b1e0facbf83b0595ac504850c1f9b830878ec477b11d77a6d689960d980` |
| `src/event_alpha_v71/causality.py` | `5dc0913f5494dd962cff18a7e27dc5e90bc071f69ab3caf52c3ba9f60573a176` |
| `src/event_alpha_v71/config.py` | `db01e9825b628ab5b9eefdc88840b0041555eee09677194b0de3e37ebf878841` |
| `src/event_alpha_v71/data.py` | `11502ebf374a6ddcee9d810345bbf14de2159fb94ef688de9e8ba441fd2514f7` |
| `src/event_alpha_v71/portfolio.py` | `30a91abdd8b3c55a50fc4d239ab8b61b3e532f350e722658276779caa7f0eee2` |
| `src/event_alpha_v71/reporting.py` | `35df9780460fc5b77f69ebd6267729ac72756ac45fa9e45d3b526495a7c6dfcc` |
| `src/event_alpha_v71/run.py` | `2529b58453f8daaa218c49033853e29985e31ac9ea2d05a07d6c90966182d8b4` |
| `src/event_alpha_v71/trend.py` | `28a52754606e5ae6f8d996ed3e130becd6893cbb23b1b6d275ace024690914c2` |
| `src/event_alpha_v71/validation.py` | `e6e8dc585367338e8f9bef230b8430c6e95055c2edc0b7e361a82d5a16b12a5f` |
| `tests/event_alpha_v71/test_v71_accounting.py` | `df704dc8bf6fc904e20ae91aa65a28ee325dd63975ddb96cdeb4bdede6a6b285` |

## Historical cache hashes

Unchanged from V7.1.

| File | SHA256 |
|---|---|
| `outputs/event_alpha/ohlcv_2016_2026.parquet` | `7517942a30d79f4d1ed33911611b21e3a06fe245ff4f19ad12a6a737071a6ebf` |
| `outputs/event_alpha/sec_form4_purchases_2016_2026.parquet` | `934746fea4fa47f52a57f69b3e21ab16938c6f383a341363bb33a8dab68ba560` |
| `outputs/event_alpha_v5/universe_sp500.csv` | `89bc4ee4de4e2c5794f7face23e2e3818a3ec9ecfae02d5ed9aaa5485f238de5` |
| `outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet` | `93e5ca9649f2727cf3f1d5ba816bef04d16fe105256a0b248052229323b91cf7` |
| `outputs/event_alpha_v5/sec_form4_purchases.parquet` | `d76efe605f46c35ab51ae8d69d035b761f42bf50ca9facbd2b9cb6a2642750d1` |
| `outputs/event_alpha_v5/earnings_8k.parquet` | `1496a271624b2418c914b35e4a6fd070dccc0bd1857d2bd0ef53c889f1287d28` |
| `outputs/event_v7/etf_ohlcv.parquet` | `f6dbb4563ef33b259fbf1f737aba16083a26bbf6cdbfe3713a7fdd9b1dfd0dce` |

Treasury bill files remain in `outputs/event_v71/rates/`. Caches are read-only. `outputs/` stays out of Git.

## Calendar and configuration

- Evaluation calendar: 121-name sessions from 2016-01-04 through 2026-12-14.
- ISO weeks: 572.
- Equity cost: 15 bps per side. ETF cost: 5 bps per side.
- Volatility target: 8%. Maximum gross exposure: 100%.
- Name cap 10%, sector cap 30%, concurrency 15.
- Next-open execution. Yahoo adjusted prices as total-return units.
- Cash haircut: 50 bp annual. Credited cash yield floored at zero.
- Risk-free benchmark uses the unhaircut known rate.

## V7.1 reference targets

These are reproduction controls, not V7.2 results.

- V71_0 / V7_0: Sharpe 1.0775172699535986, CAGR 0.0974323124861844, drawdown -0.1306383639046271, 1,133 entries.
- V71_4: Sharpe 1.4464395164450063, CAGR 0.07899846835843086, drawdown -0.06469069090987822.
- V71_5: Sharpe 1.52301529751656, CAGR 0.08343844832231834, drawdown -0.06359916398087784.
- V71_6: Sharpe 1.3774094369465706, CAGR 0.08846326003630275, drawdown -0.0977497999167044.

## Corrections to be applied

### A1. Consistent excess Sharpe

Every book reports conventional net Sharpe and excess Sharpe against the same historical risk-free series. Whether idle cash earns interest is independent of the risk-free deduction. If the risk-free series is unavailable, excess Sharpe is unavailable. Conventional Sharpe is never substituted.

### A2. Ledger-derived equity frequency

Funded equity entries are counted from attributed event holdings with positive applied capital. ETF reallocations, hedge adjustments, resizing, partial fills and internal transfers are not equity entries. The historical constant 1,133 is a reconciliation target, not an input.

### A3. Treasury day count

The source is the official US Treasury daily 13-week coupon-equivalent yield. Coupon-equivalent yields use a 365- or 366-day year. Accrual uses actual calendar days between consecutive valuation timestamps, split at year boundaries. Terminal liquidation does not accrue an extra day. The rate known at a session is the last published rate strictly before that session. This is a Treasury rate proxy, not an executable broker cash product.

### A4. True calendar CAGR

Session CAGR remains the historical gate metric and uses 252 sessions. Calendar CAGR uses elapsed calendar time between the first and last valuation timestamps. Both are reported.

### A5. Expectancy semantics

Combined books attribute P&L to funded equity events using applied event weights. ETF episodes stay separate. Gate results are PASS, FAIL or UNAVAILABLE. Unavailable never counts as a pass. The equity-event expectancy gate uses funded-event net return on initial attributed capital.

## Books

| Book | Definition |
|---|---|
| V72_0 | Corrected equity-event benchmark. Same V7.1 equity path, corrected metrics and ledger frequency |
| V72_1 | Corrected combined zero-yield benchmark, V71_4 path with corrected metrics |
| V72_2 | Corrected combined cash-inclusive benchmark, ACT/365-366 accrual |
| V72_3 | Corrected single-risk-layer diagnostic |
| V72_4 | Equity benchmark with equivalent cash treatment on genuine uninvested capital |

## Validation

- V7.1 reproduction tolerance: absolute Sharpe, CAGR and drawdown differences <= 1e-9 for V71_0; <= 1e-8 for V71_4 path metrics before cash-day-count changes.
- Paired circular block bootstrap: 5,000 draws, seed 42, blocks 20 and 60.
- Comparisons: V72_1 vs V72_0, V72_2 vs V72_4, V72_2 vs V72_1, V72_3 vs V72_1.
- V72_2 vs V72_4 uses identical cash-rate and risk-free assumptions.
- All 2016-2026 results are retrospective. 2025-2026 is not an untouched holdout.

## Frozen targets

Unchanged.

- Net Sharpe >= 1.50
- Session CAGR >= 10%, stretch 15%
- Maximum drawdown magnitude <= 15%
- Equity-event entries >= 1.50 per ISO week; preferred band 1.50 to 2.00
- Positive funded-event net expectancy
- Positive Sharpe at 1.5x costs

Report strict-band and minimum-frequency verdicts separately.

## Decision labels

`ACCOUNTING_NOT_RECONCILED`, `DATA_BLOCKED`, `REJECT`, `RESEARCH_DIVERSIFIER`, `CONTINUE_RESEARCH`, `ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW`.

V8 performance evaluation does not start until V7.2 is verified and locally committed, unless a material accounting failure blocks candidate evaluation. Independent V8 data research may continue in that case.
