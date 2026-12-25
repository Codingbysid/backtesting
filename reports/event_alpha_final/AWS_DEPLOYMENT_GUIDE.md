# AWS deployment guide

Package: `deploy/event_alpha_final/`

- Job: `event-alpha-v9-final-paper`
- Prefix: `event-alpha-v9-final/`
- Database: `event_alpha_v9_final.sqlite`
- Schedule: 16:35 America/New_York, currently DISABLED in the package
- CCFA resources are not reused

This task did not provision AWS resources, enable schedules, or deploy externally.

Persistence requires single-writer execution, version checks, consistent SQLite snapshots, and versioned backups. Last-writer-wins uploads are not allowed.

Rollback restores the latest Event Alpha backup. It must not write `data/paper_trading.db`.
