# Event Alpha V10 — Frozen Fundamental Alpha Research Protocol

Frozen on `2026-12-21` **prior to computing or inspecting any S10, S11, or S12 forward returns or V10 portfolio results**.

## 1. Research Objective & Governance
- Test whether point-in-time SEC fundamental financial information provides incremental predictive power independent of existing price momentum (`S4`), insider purchase clusters (`S1`), earnings reactions (`S2`), and defensive ETF trend (`S5`).
- MSU WRDS is strictly excluded. Only independently accessible public-domain SEC EDGAR / U.S. Treasury data and existing local caches with documented licensing status are used.
- Portfolio allocation research on existing signals is frozen. No variants may be added, removed, or tuned after inspecting results.

## 2. Security Universe Classifications
- **U0 (`SURVIVOR_UNIVERSE`):** Existing 121-name balanced equity list (11 sectors x 11 names; 3 names `AVB`, `EQR`, `EA` have sparse cached OHLCV).
- **U1 (`PARTIAL_POINT_IN_TIME`):** Date-added filtered U0 sensitivity test (`membership_effective_from <= asof` AND `membership_known_at <= asof`). Not unbiased.
- **U2 (`DATA_BLOCKED`):** Full historical point-in-time S&P 500 reconstruction requires licensed historical prices and delisting proceeds for removed constituents; not fabricated.

## 3. Filing Availability & Point-in-Time Rules
- Sources: SEC EDGAR `companyfacts` + `submissions` (`10-K`, `10-Q`, `10-K/A`, `10-Q/A`), history starting `2013-01-01`.
- `known_at`: exact SEC `acceptanceDateTime` converted to UTC when available; otherwise conservative `23:59:59 ET` on `filing_date`.
- One full completed XNYS trading session separates `known_at` from earliest execution (`09:30 ET` next open). Early-close sessions (`13:00 ET`) and `America/New_York` DST are handled explicitly.
- Accounting `period_end` is NEVER used as information availability date.
- Original filings are preserved; later amendments become observable ONLY at the amendment's `known_at`.
- Maximum statement age: `180` calendar days. Missing inventory and missing financial facts are NEVER imputed with zero.

## 4. Frozen Signal Definitions
- **S10 — Earnings Quality / Accruals**
  - Eligible: non-Financial, non-REIT (`sector not in {"Financials", "RealEstate"}`), 4 consecutive discrete flow quarters, positive `assets_q0` & `assets_q4`, age `<= 180d`.
  - Formula: `QUALITY = -(TTM_NI - TTM_CFO) / ((assets_q0 + assets_q4) / 2)`.
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `60` trading sessions, long-only, one active S10 event per issuer, entry only on newly available disclosure.
- **S11 — Revenue & Operating-Margin Acceleration**
  - Eligible: all sectors with 6 consecutive discrete quarters and strictly positive revenues (`t, t-1, t-4, t-5`), age `<= 180d`.
  - Formula: `ACCEL = (Rev_t/Rev_{t-4}-1) - (Rev_{t-1}/Rev_{t-5}-1)`; `MARGIN_CHG = (OI_t/Rev_t) - (OI_{t-4}/Rev_{t-4})`; `SCORE = 0.5*IndustryZ(ACCEL) + 0.5*IndustryZ(MARGIN_CHG)` (2.5%/97.5% winsorized).
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `40` trading sessions, long-only, one active S11 event per issuer, no price-increase requirement.
- **S12 — Working-Capital Efficiency**
  - Eligible: non-Financial, non-REIT, both `accounts_receivable` and `inventory` reported (never zero-filled), positive prior-year denominators, age `<= 180d`.
  - Formula: `AR_EXCESS = AR_GROWTH - REV_GROWTH`; `INV_EXCESS = INV_GROWTH - REV_GROWTH`; `SCORE = -0.5*IndustryZ(AR_EXCESS) - 0.5*IndustryZ(INV_EXCESS)` (2.5%/97.5% winsorized).
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `40` trading sessions, long-only, one active S12 event per issuer.

## 5. Frozen Portfolio Matrix (`V10_0`..`V10_13`)
- `V10_0`: Reproduced `V9_0` (equal-risk cash-inclusive benchmark)
- `V10_1`: Reproduced `V9_1` (equity-only cash reference)
- `V10_2`: Reproduced `V9_2` (60/40 balanced benchmark)
- `V10_3`: Standalone `S10`
- `V10_4`: Standalone `S11`
- `V10_5`: Standalone `S12`
- `V10_6`: 80% `V9_0` + 20% `S10`
- `V10_7`: 80% `V9_0` + 20% `S11`
- `V10_8`: 80% `V9_0` + 20% `S12`
- `V10_9`: 80% `V9_2` + 20% `S10`
- `V10_10`: 80% `V9_2` + 20% `S11`
- `V10_11`: 80% `V9_2` + 20% `S12`
- `V10_12`: 70% `V9_0` + 10% `S10` + 10% `S11` + 10% `S12`
- `V10_13`: 70% `V9_2` + 10% `S10` + 10% `S11` + 10% `S12`

Unused budgets stay in physical cash (never redistributed). Physical share accounting with single netted execution fees, 100% gross cap, 10% position cap, 30% sector cap, 15 concurrent lot cap, 8% annualized vol target (`shift(2).rolling(63)`), 15 bps/side equity cost, 5 bps/side ETF cost, historical Treasury yield minus 50 bps annual haircut (zero floor).

## 6. Frozen Performance Gates & Rejection Criteria
- Conventional net annualized Sharpe `>= 1.50`
- Net session CAGR `>= 10%` (stretch `15%`)
- Maximum drawdown magnitude `<= 15%`
- Funded equity-event entries `>= 1.50`/ISO week (preferred band `1.50–2.00`)
- Positive funded-event net expectancy
- Positive Sharpe at `1.5x` execution costs
- Paired circular block bootstrap: `5000` draws, seed `42`, block lengths `20` and `60`.
- Matched random controls: `500` draws matching industry, decision session, lagged liquidity, horizon, and cost.
- Verdicts: `ACCOUNTING_NOT_RECONCILED`, `DATA_BLOCKED`, `INSUFFICIENT_COVERAGE`, `REJECT`, `RESEARCH_DIVERSIFIER`, `CONTINUE_RESEARCH`, `ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW`.
- Retrospective disclosure: 2016–2026 has been examined across prior generations; all results are retrospective.
