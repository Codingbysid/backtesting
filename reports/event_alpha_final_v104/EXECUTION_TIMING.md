# Event Alpha V9.0 Final — Execution-Time Causality Audit (v1.0.4)

## Executive Verdict: **`CANONICAL_REPLAY_PRESERVED` / `FORWARD_PAPER_PREOPEN_FIXED`**

All `2,753` sessions were independently reconstructed without referencing the precomputed `_replay_long` scale series.

## Exact Information-Availability Trace

| Component | Earliest Availability | `CANONICAL_REPLAY` | `FORWARD_PAPER` (`PREOPEN_FIXED`) |
|---|---|---|---|
| S1 (Form 4 clusters) | SEC acceptance timestamp + 1 full XNYS session | `T` close | `T` close (before `T+1` open) |
| S2 (8-K Item 2.02 reaction) | `T` close | `T` close | `T` close (before `T+1` open) |
| S4 (Momentum pullback) | `T` close | `T` close | `T` close (before `T+1` open) |
| ETF rebalance instructions | Weekly `T` close | `T` close | `T` close (before `T+1` open) |
| Equal-risk allocation (`extra_lag=1`) | Returns completed strictly before `T+1` | `T` open-to-open | `T` open-to-open (placeholder-invariant) |
| Equity volatility scale (`scale[i]`) | **`T+1` open** (`raw_bar[i-1] = open[i]/open[i-1]-1`) | Uses `open[T+1]` | **Uses `open[<= T]` ONLY (`_preopen_scale`)** |
| Physical cash & positions | Prior settlement + Treasury rate `< T` | `T` close | `T` close |
| Target weights & share qty | Derived from above | Frozen at `T+1` open | Frozen strictly `< T+1 09:30 ET` |
| Execution prices | Opening auction `T+1 09:30 ET` | `open[T+1]` | `open[T+1]` (no retroactive resize) |

## Root Finding: Volatility Scale Timing Difference

In `scripts/event_alpha/run_v5_alpha.py::replay_lots`, `scale[i]` computes `_forecast_vol(unscaled_hist)` where `unscaled_hist[i-1]` equals `raw_bar[i-1]`, which depends on `opens[i] / opens[i-1] - 1`. Observing `opens[i]` at `T+1` cannot guarantee a simultaneous fill at `opens[i]`.

- **Historical parity preserved:** `CANONICAL_REPLAY` retains the exact research formula (verified bit-for-bit).
- **Forward realism enforced:** `FORWARD_PAPER` (`PREOPEN_FIXED`) computes `_preopen_scale(inputs, next_exec)` strictly using returns completed before `next_exec` (latest observed price is `opens[T]`, strictly prior to `T+1` 09:30 ET cutoff).
- **Immutable pending orders:** `refresh_pending_execution_targets()` no longer mutates `orders.target_weight`. Any post-open difference between `preopen_scale` and `canonical_scale` is appended to the new `execution_adjustments` table (`reason='POST_OPEN_SCALE_AUDIT_ONLY'`) with explicit `observed_utc`, `calculated_utc`, and `execution_eligible_after_utc` timestamps. Blocked (`BLOCKED_AUDIT`) and filled (`FILLED`) orders reject adjustments.

## Independent Volatility Scale Verification (31 Representative Sessions)

| Metric | Value |
|---|---:|
| Total reconstructed sessions | `2,753` |
| Sampled regime sessions | `31` (`>= 30` required) |
| Regimes covered | ETF rebalance (`10`), Entry (`9`), Exit (`12`), Vol spike (`11`), Holiday week (`9`), Cash-only (`8`) |
| `max |canonical_scale - precomputed_scale|` | **`0.0`** |
| `max |preopen_scale - canonical_scale|` | `0.545799` |
| `IDENTICAL` | `7` |
| `EXECUTION_ASSUMPTION_DIFFERENCE` | `24` |
| `IMPLEMENTATION_DEFECT` | **`0`** |
| `FUTURE_INFORMATION` | **`0`** |

No intraday prices are invented. When `ExecutionProvenance` is `POST_OPEN`, `validate_execution_timing()` strictly requires `fill_price_utc > decision_utc`.

Artifacts: `outputs/event_alpha_final/launch_audit/vol_scale_audit.csv`.
