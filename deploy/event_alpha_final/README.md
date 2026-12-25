# Event Alpha V9.0 final paper deployment package

This package is local and deployment-ready. It does not provision AWS resources, enable schedules, or incur cloud charges.

- Job name: `event-alpha-v9-final-paper`
- Storage prefix: `event-alpha-v9-final/`
- Database: `event_alpha_v9_final.sqlite`
- CCFA database key is not reused
- Schedule timezone: `America/New_York`
- Real-money execution: disabled

## Local validation

```bash
/usr/local/bin/python3.13 -c "from deploy.event_alpha_final.persist import assert_isolated, DB_KEY; assert_isolated(DB_KEY); print(DB_KEY)"
```

## Rollback

Restore the latest versioned SQLite snapshot under `event-alpha-v9-final/backups/`. Do not overwrite `data/paper_trading.db`.
