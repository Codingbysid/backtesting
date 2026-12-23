# Event Alpha V12 — Frozen Research Protocol

Status: **FROZEN prior to calculating any V12 return outcomes.**

## Primary Hypotheses (Long-Only, 40-Session Holding Period)

- **S13 — Annual revenue guidance increase:** Comparable full-year revenue midpoint exceeds the latest prior midpoint for the same fiscal period (`period_end`, `currency`, `reporting_scope`). Score: `(mid_t - mid_{t-1}) / |mid_{t-1}|`.
- **S14 — Annual diluted EPS guidance increase:** Comparable full-year diluted EPS midpoint increases for the same fiscal period, currency, scope, and accounting basis (**GAAP and ADJUSTED strictly separated**). Score: `(mid_t - mid_{t-1}) / causal_price`.
- **S15 — Joint revenue and EPS guidance increase:** Revenue and comparable EPS guidance are both raised in the same accession for the same fiscal year.

## Execution & Accounting Constraints

- One active event per issuer per sleeve; no magnitude threshold optimization; no ML; no price-confirmation filters.
- Conservative PIT execution: `known_at` (SEC acceptance timestamp) must precede one full completed XNYS session before entry at the following open.
- Equity transaction cost: 15 bps per side; ETF: 5 bps per side; 8% vol target; 100% max gross; 10% max position; 30% max sector; 15 max concurrent; Treasury cash yield with 50 bps annual haircut floored at 0%.
- Unchanged guidance, narrowed ranges, withdrawals, and downward revisions are diagnostic only.

## Screening Gates (Before Portfolio Simulations)

1. Independently validated extraction (`>= 95%` precision, `>= 90%` exact complete-record accuracy, zero human-label fabrication).
2. At least `100` eligible events per candidate.
3. At least `20` distinct issuers per candidate.
4. Positive 40-session matched-control excess return.
5. Positive 40-session sector-adjusted mean return.
6. Zero unresolved look-ahead defects.

## Frozen Portfolio Matrix (Conditional on Gates)

- `V12_0`: Frozen V9_0 | `V12_1`: Frozen V9_2
- `V12_2..V12_4`: Standalone S13, S14, S15
- `V12_5..V12_7`: 80% V9_0 + 20% {S13, S14, S15}
- `V12_8..V12_10`: 80% V9_2 + 20% {S13, S14, S15}

## Licensing & Universe Scope

- SEC EDGAR official filings: `APPROVED_FOR_INTENDED_USE`. MSU WRDS: `BLOCKED` (excluded).
- Universe `U0` (121 surviving issuers) carries survivorship bias; `U2` remains `DATA_BLOCKED`. All 2016–2026 analyses are retrospective.
