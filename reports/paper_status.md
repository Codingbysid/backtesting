# US Gulf Paper Trading Status (`buoy_only`)
- **Updated (UTC):** 2026-12-01 16:46:50
- **Settled Bars:** 729 (`2024-01-03` -> `2026-11-27`)
- **NAV:** $138,404.51 (Cum Ret: +38.40%)
- **Live Paper Sharpe:** 1.38 (OOS Backtest Ref: 1.63 at a flat 10 bps)
- **Max Drawdown:** -10.81% (Current: -0.65%)

## Latest Signal (Next-Open Target)
- **Signal Date:** `2026-11-30` | **Regime:** `FLAT` | **Hold Bars Left:** 0
- **Buoy Physical z:** 0.93 (staleness: 0d) | **News z:** -1.20
- **Target Weights:** `FRO`=+0.00, `STNG`=+0.00, `USO`=+0.00
- **Note:** No gate triggered on 2026-11-30 (buoy_phys_z=0.93, news_z=-1.20)

## Schedule

Run after the US cash close. 21:30 UTC is 16:30 EST and 17:30 EDT.
On Asia/Kolkata that is 03:00 the next morning, Tuesday through Saturday.

```cron
0 3 * * 2-6 cd "/Users/siddharthgupta/Downloads/Documents/word qaunt" && /usr/local/bin/python3.13 scripts/paper_trade_us_gulf.py --mode run >> logs/paper_cron.log 2>&1
```
