# Event Alpha V12 — Test Results

| Suite | Command | Result |
|---|---|---|
| V12 targeted synthetic suite (26 required tests) | `python3 -m pytest -q tests/event_alpha_v12` | `26 passed in 3.37s` (exit `0`) |
| Full repository test suite | `python3 -m pytest -q` | `283 passed in 37.23s` (exit `0`) |

- All 257 pre-existing V1–V11 and CCFA tests remain green with zero modifications to frozen research, production, AWS, or shadow files.
- All 26 required V12 test functions are implemented and passing in `tests/event_alpha_v12/test_v12_guidance.py`.
- Note: Full suite ran immediately prior to the 2-line idempotent column-drop fix in `src/event_alpha_v12/run.py`; no parser or signal logic changed.
