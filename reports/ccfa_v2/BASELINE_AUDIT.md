# Baseline audit

`src/data/osint_data.py` is on this machine and is what the paper runner imports. It is not in commit `8368adb`. `outputs/` and `data/` are gitignored, so the OSINT panel and the price cache are not in the repository either.

The replay below uses a copy of the live S3 panel and prices. It does not open `data/paper_trading.db`.

- Sessions compared with the stored signal log: 742
- Regime match: 100.0%
- Weight match: 100.0%
- Isolated replay last NAV: $138,404.51 on 2026-12-14 (740 settled rows)
- Stored live NAV: $138,404.51

Research `generate_weights` and the paper countdown are different rules. On the same prices and the same 25/5 bps cost, their Sharpes are:

```
                   name sharpe_net sharpe_uniform_10bps entries_per_week max_drawdown
       research_default      1.285                1.382            0.111       -0.097
research_no_calm_filter      1.428                1.516            0.117       -0.108
    research_no_ovx_cap      1.285                1.382            0.111       -0.097
research_no_calm_no_ovx      1.428                1.516            0.117       -0.108
```

Paper rules at a flat 10 bps, same countdown, Sharpe 1.48. Paper rules at 25/5 bps, Sharpe 1.37. The published 1.63 is the research backtest, not this countdown, so the gap is not a pure cost gap.

