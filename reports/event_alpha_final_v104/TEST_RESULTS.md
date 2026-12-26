# Event Alpha V9.0 Final — Test Results (`v1.0.4`)

Python runtime: `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3` (`exchange_calendars 4.13.4`).

| Suite | Command | Result |
|---|---|---|
| Targeted (`tests/event_alpha_final`, incl. 18 new `test_launch_v104.py` functions covering all 22 checks) | `pytest -q tests/event_alpha_final` | **`121 passed in 519.13s`** (exit `0`) |
| Full repository suite | `pytest -q` | **`580 passed in 636.73s`** (exit `0`) |

## Verified Checks
- Pre-open causality (`PREOPEN_FIXED`), post-open timestamps (`POST_OPEN`), no retroactive fills.
- Independent causal volatility scale across `31` regime sessions (`max |canonical - precomputed| = 0.0`, `0` implementation defects, `0` future information).
- Immutable `orders.target_weight` with `execution_adjustments` audit table; `BLOCKED_AUDIT` orders preserved untouched.
- Manual `phase_refresh_decision` respects readiness, reconciliation, cutoff, and stale-market-data checks.
- Idempotent replacement decision (`revision=2`) with single active decision per execution session.
- AWS invocation-specific `run_id`, strict `ALLOWED_PHASES` allowlist (`initialize` and `reproduce` rejected).
- Mocked S3 restore, persist, SHA-256 verification, conditional write conflict, missing snapshot rejection, seed no-overwrite protection, and full failure propagation (`ok=False`).
- Rebuilt `release_bundle_v104.tar.xz` (`10.62 MB`, checksum verified) boots cleanly in an isolated temporary directory (`engine="1.0.4"`).
- Historical parity (`run_parity()`) passed; CCFA database and prefix strictly untouched.
