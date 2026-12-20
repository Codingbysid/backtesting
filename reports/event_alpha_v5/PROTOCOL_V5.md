# Event Alpha V5 — Frozen Protocol

Frozen on 2026-12-19 before any V5 strategy result was computed.

## User-updated gates

- Funded entries per week: `>= 1.50` on the shared ISO-week calendar, including zero weeks. `2.00` is preferred and still reported.
- Net Sharpe target: `1.50`. The older `1.40` hurdle is also reported.
- Max drawdown magnitude: `<= 12%`.
- Positive net expectancy and positive Sharpe at `1.5x` costs.
- Every book uses the same calendar. No ML ranker.

## What is already known (not a holdout)

V4_D on the 121-name panel printed Sharpe `0.989`, `1.823` entries/week, drawdown `-11.23%`. Yearly Sharpe was negative in 2018 and 2022. Those facts were observed before this protocol was written. No V5 threshold is fit to those years.

## Data rules

- Prices: Yahoo adjusted OHLCV, `2016-01-01` through `2026-12-16`, next-open execution.
- Liquidity: lagged 20-day median dollar volume `>= $5M` and lagged price `>= $5`.
- Expanded universe: union of the current S&P 500 Wikipedia list and the original 121 names. Wikipedia `Date added` is a crude point-in-time eligibility filter. Delisted former members remain missing. Survivorship bias is disclosed, not imputed.
- Form 4: SEC quarterly ZIPs, including `2026q2` and `2026q3` at the current `datastandardsinnovation` path. `2026q4` is unpublished. Missing acceptance timestamps use the next trading day after `FILING_DATE`.
- Earnings timestamps: SEC 8-K / 8-K/A filings whose item list contains `2.02`. Yahoo `earnings_dates` stopped updating after May 2025 in the probe and is not the primary clock.
- Costs: `15` bps per side on stocks. Sector-ETF hedge legs pay `5` bps per side plus `50` bps/year borrow.
- Risk overlay: `8%` volatility target, never levered above `1.0`. Frozen from V3/V4.

## Frozen sleeves

- `S1_form4_cluster_60d`: `>= 2` insiders, 10-session window, `>= $100k`, hold 60. Same as V4.
- `S2_pead_gap_20d`: V4 gap proxy, hold 20. Control sleeve only.
- `S2_earn_20d`: 8-K item 2.02 known by the signal close; signal-day close-to-close return `>= +2%`; hold 20; 20-session ticker cooldown.
- `S4_mom_pullback_20d`: V4 momentum-leader quiet pullback, hold 20.

8-K timing: acceptance before 15:45 ET on a trading day can signal that day; otherwise the next trading day. The engine fills the next open.

## Predeclared trials

| ID | Universe | Sleeves | Caps | Overlay |
|---|---|---|---|---|
| V5_0 | original 121 | V4 S1+S2_gap+S4 | 10% / 30% / 15 | 8% VT (V4_D anchor) |
| V5_A | original 121 | S1+S2_earn+S4 | 10% / 30% / 15 | 8% VT |
| V5_B | S&P 500 union, date-added filter | V4 S1+S2_gap+S4 | 10% / 30% / 15 | 8% VT |
| V5_C | S&P 500 union, date-added filter | S1+S2_earn+S4 | 10% / 30% / 15 | 8% VT |
| V5_D | S&P 500 union, date-added filter | S1+S2_earn+S4 | 5% / 20% / 20 | 8% VT |
| V5_E | original 121 | V4 S1+S2_gap+S4 | 10% / 30% / 15 | sector-residual hedge, gross `<= 100%`, 8% VT |
| V5_F | S&P 500 union, date-added filter | S1+S2_earn+S4 | 5% / 20% / 20 | sector-residual hedge, gross `<= 100%`, 8% VT |

V5_0 must reconcile to V4_D Sharpe `0.989` and drawdown `-11.23%` within `0.005` / `0.20` percentage points.

No trial is added after results are viewed. Live V1, AWS, CCFA shadows, and `reports/event_alpha_v3/` stay untouched.

## Decision rule

`RESEARCH_CANDIDATE_NOT_READY` unless a predeclared book clears frequency `>= 1.50`, net Sharpe `>= 1.50`, drawdown magnitude `<= 12%`, positive expectancy, and positive `1.5x` cost Sharpe. Meeting `1.40` but not `1.50` is reported as a partial miss. All figures remain retrospective.
