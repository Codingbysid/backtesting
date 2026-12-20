# Event Alpha V5 — Decision Report

**Verdict:** `RESEARCH_CANDIDATE_NOT_READY`

Retrospective. Protocol frozen in `PROTOCOL_V5.md` before these results.
User gates: frequency `>= 1.50`/week, Sharpe target `1.50`, drawdown magnitude `<= 12%`.

- SPY buy-and-hold Sharpe `0.8581`, CAGR `14.03%`, Max DD `-32.05%`
- V5_0 reconciled to V4_D: Sharpe `0.9889`, drawdown `-11.23%`, `1.823`/week
- Highest Sharpe: `V5_A_121_earn` SR `0.9979`, `2.042`/week, DD `-13.34%`, frozen 2025–26 SR `1.1585`

No predeclared book reached Sharpe `1.50`. Expanding from 121 mega-caps to the current S&P 500 raised candidate counts and diluted per-lot expectancy. Sector-residual hedges cut beta and also cut Sharpe.

## Data actually used

- Universe: 503 current S&P 500 names plus 3 original-only names. Wikipedia `Date added` blocked pre-membership trading.
- Prices: 518 downloaded series through `2026-12-15`. `AVB`, `EA`, and `EQR` had no Yahoo history. `D` and `DOV` were patched after the first download timeout.
- Form 4: all 43 quarters `2016q1`–`2026q3` downloaded, including the relocated `2026q2`/`2026q3` ZIPs. `16,415` purchase rows, `463` tickers, last signal `2026-10-01`, `611` rows after `2026-03-20`. `2026q4` is unpublished.
- Earnings clock: `34,874` SEC 8-K item 2.02 filings on `500` tickers, acceptance timestamps through `2026-12-18`.
- Survivorship remains: current members and surviving original names only.

## Comparison

```
                  strategy  n_trades  trades_per_week  freq_pass_1_5  freq_pass_2_0  net_sharpe  frozen_25_26_sr  max_dd_pct  expectancy_bps  spy_beta  sr_1_5x
           V5_0_anchor_v4d      1043            1.823           True          False      0.9889           0.9155      -11.23          224.64    0.3673   0.8805
             V5_A_121_earn      1168            2.042           True           True      0.9979           1.1585      -13.34          212.52    0.3761   0.8785
              V5_B_spx_gap      1261            2.205           True           True      0.6325           0.8330      -11.96          148.08    0.3766   0.5112
             V5_C_spx_earn      1267            2.215           True           True      0.7895           0.4587      -11.55          199.16    0.3724   0.6660
         V5_D_spx_earn_div      2077            3.631           True           True      0.6603           0.0771      -11.84          160.05    0.3859   0.5291
         V5_E_121_residual      1043            1.823           True          False      0.5638           0.6506       -6.50           18.05    0.0690   0.3708
V5_F_spx_earn_div_residual      2077            3.631           True           True     -0.0808          -0.6745      -11.29           -2.57    0.0479  -0.3197
```

Residual `expectancy_bps` is a 20-session scaling of mean daily net return, not a lot-level average.

## What changed versus V4_D

- Replacing the gap proxy with timestamped 8-K reactions on the original 121 names lifted frequency from `1.82` to `2.04` and frozen 2025–26 Sharpe from `0.92` to `1.16`. Full-sample Sharpe stayed `1.00`. Drawdown worsened to `-13.34%`.
- On that 121-name book, funded S2 earnings lots averaged `+157` bps. S1 stayed large at `+480` bps. S4 stayed near `+216` bps.
- On the S&P 500 earnings book, S1 expectancy rose to `+682` bps, but S2 earnings fell to `+75` bps and S4 fell to `+135` bps. The extra names added trades faster than they added alpha.
- Smaller 5% lots raised frequency to `3.63`/week and cut 2025–26 Sharpe to `0.08`.
- Dollar-neutral sector hedges took beta from `0.37` to `0.07` and Sharpe from `0.99` to `0.56` on the 121-name V4 list. The expanded residual book lost money.

## Gates

- `V5_0_anchor_v4d`: `4/5` (freq>=1.50, dd>=-12%, exp>0, sr_1.5x>0)
- `V5_A_121_earn`: `3/5` (freq>=1.50, exp>0, sr_1.5x>0)
- `V5_B_spx_gap`: `4/5` (freq>=1.50, dd>=-12%, exp>0, sr_1.5x>0)
- `V5_C_spx_earn`: `4/5` (freq>=1.50, dd>=-12%, exp>0, sr_1.5x>0)
- `V5_D_spx_earn_div`: `4/5` (freq>=1.50, dd>=-12%, exp>0, sr_1.5x>0)
- `V5_E_121_residual`: `4/5` (freq>=1.50, dd>=-12%, exp>0, sr_1.5x>0)
- `V5_F_spx_earn_div_residual`: `2/5` (freq>=1.50, dd>=-12%)

Every book missed Sharpe `1.50`. The 121-name mega-cap panel is still the only place this event set has a Sharpe near `1.0`.

Live V1, AWS, CCFA shadows, and `reports/event_alpha_v3/` were not modified.
