# Event Alpha V7 — Data Audit

## Inputs

V7 reused the six V6 offline caches. Hashes are in `outputs/event_v7/run_001/provenance.json` and match the V6 provenance. No V6 cache was regenerated.

Defensive ETF prices for TLT, IEF, GLD, DBC, UUP, and SPY were downloaded from Yahoo Finance into `outputs/event_v7/etf_ohlcv.parquet`. The file covers 2015-01-02 through 2026-12-15 with no missing opens or closes. Evaluation uses the 121-name calendar from 2016-01-04 through 2026-12-14. This cache is isolated from the V6 inputs. `outputs/` remains gitignored.

## Prices

The 121-name calendar still ends on 2026-12-14 because the cached SPY bar on 2026-12-15 is missing. `AVB`, `EA`, and `EQR` remain fully missing. `DOW` remains a partial history. No funded V7_0 lot had five or more unchanged closes during its hold. The loader does not forward-fill prices. Repeated unchanged closes on names such as SW, FERG, and AMCR remain disclosed from the V6 audit.

## Survivorship

The 121-name book is a contemporary liquid-name list. The wider universe is current S&P 500 membership plus addition dates. Former members that left the index are absent. Delisted prices were not reconstructed. Historical performance remains survivorship-biased. V7 did not rebuild a point-in-time universe.

## Accounting

V6_F lot reconciliation had already matched daily net returns. V7_0 reproduced that path. Drawdown uses NAV starting at 1. Volatility targeting uses prior unscaled portfolio returns only. The first bars have no forecast and use scale 1. Beta is unused in the long-only V6_F replay. Close-return volatility and beta tables are shifted by one session.

One V7_0 pair of funded lots overlapped in the same ticker across sleeves. Capacity rejects remain distinct from duplicate skips.

## Combination costs

The first combination pass scaled already-net return streams and did not charge the cost of changing the mix. The decision metrics for V7_D and V7_F charge 15 bps on equity-leg mix changes and 5 bps on defensive-ETF mix changes. V7_A is reported before that mix cost and already misses both return gates, so the uncosted figure is an upper bound.
