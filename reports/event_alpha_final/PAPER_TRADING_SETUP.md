# Paper trading setup

Account ID: EVENT_ALPHA_V9_FINAL
Database: data/event_alpha_v9_final.sqlite
Initial capital: $100,000.00

This account is separate from CCFA, P4/P6, and research ledgers. No broker connectivity is enabled.

Cold start: outstanding historical equity events whose eligible session is on or before activation are recorded as COLD_START_SKIPPED. They are not entered retroactively.

Daily command:

```bash
/usr/local/bin/python3.13 -m src.event_alpha_final.runner --phase daily
```

Status command:

```bash
/usr/local/bin/python3.13 -m src.event_alpha_final.runner --phase status
```

Post-close decision time is 16:35 America/New_York on XNYS sessions. Opening settlement waits for reliable opening prices. Default `python3` on this machine lacks pandas; use Python 3.13.
