# Event Alpha V2 — Decision Report (`research/event-alpha-v2`)

**Note:** All results below (including `2025–2026`) are **retrospective** evaluations on cached historical data. Zero parameters were tuned after viewing results, zero ML was used, and missing SEC Form 4 filings after **`2026-03-20`** were never imputed.

## 1. Reconciliation & Data Coverage Audit
- **Original Ledger Audit (`572` ISO weeks):** `2,773` total funded lots (`4.8479`/wk, `23` zero weeks, `108` weeks in `[2, 3]`), including `1,641` `S1+S2` lots (`2.8689`/wk).
- **Standalone `S1` & `S2` Reconciliation:** `S1` = `168` lots (`0.4082` SR) and `S2` = `1714` lots (`0.5190` SR) — **exact match** to archived controls (`168 / 0.4082` and `1,714 / 0.5190`).
- **SEC Form 4 Coverage Gap:** `3,773` purchase rows (`41` `4/A` amendments resolved, `98.49%` exact `acceptanceDateTime` timestamps) end cleanly at **`2026-03-20`** because SEC `2026q2` and `2026q3` Form 345 quarterly ZIPs return HTTP `404`. Market OHLCV continues through `2026-12-14/15`.

## 2. Five-Book Comparison Summary (`reports/event_next/STRATEGY_COMPARISON.csv`)

| book   |   trades |   weekly |   zero_share |   band_share |   longest_drought_wks |   net_sr |   recent_sr |   dd_pct |    bps |   stress_sr |   positive_folds | all_six   |
|:-------|---------:|---------:|-------------:|-------------:|----------------------:|---------:|------------:|---------:|-------:|------------:|-----------------:|:----------|
| S1     |      168 | 0.293706 |     0.770979 |    0.0437063 |                    38 |   0.4082 |      0.2768 |   -19.28 | 242.66 |      0.3846 |         0.714286 | False     |
| S2     |     1714 | 2.9965   |     0.162587 |    0.307692  |                     9 |   0.519  |      0.2394 |   -15.36 |  43.73 |      0.3527 |         0.642857 | False     |
| base   |     1807 | 3.15909  |     0.115385 |    0.309441  |                     3 |   0.623  |      0.4295 |   -26.14 |  60.63 |      0.476  |         0.785714 | False     |
| sector |     1443 | 2.52273  |     0.162587 |    0.342657  |                     4 |   0.7361 |      0.6016 |   -26.83 |  85.93 |      0.6127 |         0.714286 | False     |
| trend  |     1553 | 2.71503  |     0.222028 |    0.269231  |                    10 |   0.6145 |      0.441  |   -26.19 |  67.42 |      0.4822 |         0.785714 | False     |

## 3. Explicit Answers to the Eight Mandatory Questions

1. **Did removing S3 improve Sharpe?** **Yes.** Removing `S3` raised Net Sharpe from `0.5313` (original 3-sleeve combined) to **`0.6230`** (`1807` trades, `3.1591`/wk; SEC-matched through `2026-03-20`: `0.6309`).
2. **Did removing S3 reduce drawdown?** **Yes, moderately, but not enough.** Max drawdown improved from `-30.80%` to **`-26.14%`**, still more than double the `<= 12%` target ceiling.
3. **Did sector confirmation improve S2?** **Point estimate yes, statistically inconclusive.** Requiring `R_stock - R_etf >= +2%` cut `S1+S2` frequency cleanly into the target band (**`2.5227`/wk**, `1443` lots, `16.26%` zero weeks, `34.27%` in `[2,3]`), lifted Net Sharpe from `0.6230` to **`0.7361`** (`1.5x` cost SR **`0.6127`**, expectancy **`+85.93 bps`**), and raised `2025-26` Sharpe to `0.6016`. However, the paired block-bootstrap 95% CI vs. `base` is **`[-0.0499, +0.2928]`**, overlapping zero, and positive WF folds dropped from `78.57%` to `71.43%`.
4. **Did market trend confirmation improve S2?** **No.** Gating `S2` by `SPY > 200d SMA` reduced Net Sharpe from `0.6230` to **`0.6145`** (paired 95% CI vs `base`: **`[-0.1938, +0.1891]`**) while lifting zero-trade weeks to `22.20%`.
5. **Did any portfolio meet all six targets?** **No (`all_six = False` for all 5 books).** Every book failed `Net Sharpe >= 1.40` (best `0.7361`) and `Max DD <= 12%` (best `S2` `-15.36%`, `sector` `-26.83%`).
6. **Which improvement is statistically credible?** Only **dropping `S3` (`S1+S2` over `S1+S2+S3`)** is cleanly supported by direct per-sleeve negative expectancy in `S3` (`-5.51 bps` inside combined, `-0.2872` SR standalone at `1.5x` cost). Neither `sector` nor `trend` achieved a paired 95% bootstrap interval excluding zero vs `base`.
7. **What should we reject permanently in its current form?** **Reject `S3_ind_dislocation` permanently** in its current formulation, and **reject `trend` (`SPY > 200d SMA`)** as a filter on `S2` (no Sharpe lift, higher drought).
8. **Is there enough evidence to investigate ML ranking?** **No — not yet.** While `S1` (`+242.66 bps`) and `sector`-confirmed `S2` (`+85.93 bps`, `0.7361` SR) show real economic persistence across `1,443` lots, net Sharpe (`0.7361`) and SPY beta (`~0.52`) with `~26.8%` drawdown fall well short of the `>= 1.40` / `<= 12%` risk-adjusted hurdle on a survivorship-biased mega-cap sample. Next step should be **Event Alpha V3 (risk-adjusted / volatility sizing, drawdown control & mid-cap Form 4 universe expansion)** before touching ML.
