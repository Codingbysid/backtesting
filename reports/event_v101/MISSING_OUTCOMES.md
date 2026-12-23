# Event Alpha V10.1 — Missing Outcomes & Causality Audit

- Eligibility causality check: `eligible` has `0` True entries on bar 0 (confirming lagged construction in `data_loader.py`; nonetheless `adv` in `prepare_control_draws` applies an explicit `.shift(1)` strictly prior to `execution_date`).
- Controls are selected **strictly prior to inspecting future prices** (`np.isfinite(fwd)` removed).
- Original signal issuer (and matching `issuer_id` share classes) are excluded from every control pool.
- Zero silent redraws performed when a selected control lacks forward price data.

## Per-Signal Missingness Summary

- **S10 (`60d`):** evaluated `1019`, right-censored `23`, no-match `0`, missing observed `0`, missing control cells `0` (`0.000%`).
- **S11 (`40d`):** evaluated `402`, right-censored `9`, no-match `0`, missing observed `0`, missing control cells `0` (`0.000%`).
- **S12 (`40d`):** evaluated `183`, right-censored `8`, no-match `0`, missing observed `0`, missing control cells `0` (`0.000%`).
