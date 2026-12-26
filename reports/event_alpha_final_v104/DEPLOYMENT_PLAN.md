# Event Alpha V9.0 Final — One-Command AWS Deployment Plan (`v1.0.4`)

**Status:** Dry-run plan executed cleanly; **zero AWS resources created or modified.**

## Target Architecture (Completely Isolated from CCFA)

| Resource | Value |
|---|---|
| AWS Account | `001676203103` |
| Region | `us-east-1` |
| Lambda Function | `event-alpha-v9-final-paper` (`linux/arm64`, 300s, 1024 MB) |
| ECR Repository | `event-alpha-v9-final-paper` (`scan-on-push` ON) |
| S3 Bucket | `event-alpha-v9-final-001676203103` (versioning ON, public access blocked) |
| S3 Prefix | `event-alpha-v9-final/` |
| Account ID / DB | `EVENT_ALPHA_V9_FINAL` / `event_alpha_v9_final.sqlite` |
| IAM Roles | `event-alpha-v9-final-lambda`, `event-alpha-v9-final-scheduler` |
| CCFA Isolation | `us-gulf-paper*` and `paper_trading.db` strictly untouched |

## Existing Resource Detection (`deploy.sh --plan`, read-only)
- S3 Bucket `event-alpha-v9-final-001676203103`: `ABSENT`
- ECR Repo `event-alpha-v9-final-paper`: `ABSENT`
- Lambda Function `event-alpha-v9-final-paper`: `ABSENT`
- Bundle Checksum (`release_bundle_v104.tar.xz`): **`VERIFIED`**

## Planned Schedules (`America/New_York`, XNYS-gated, ALL CREATED `DISABLED`)
1. `09:45` — `event-alpha-v9-final-settle-0945` (`phase="settle"`)
2. `10:15` — `event-alpha-v9-final-settle-retry-1015` (`phase="settle"`)
3. `16:35` — `event-alpha-v9-final-daily-1635` (`phase="daily"`)
4. `17:00` — `event-alpha-v9-final-reconcile-1700` (`phase="reconcile"`)

## Exact Deployment Commands (Run When Ready)

```bash
# 1. Non-mutating plan & checksum verification (already run)
bash deploy/event_alpha_final/deploy.sh --plan

# 2. Provision bucket, ECR, image, and initial DB seed (preserves existing remote DB)
bash deploy/event_alpha_final/deploy.sh --apply

# 3. Verify remote state pointer and Lambda status invocation
bash deploy/event_alpha_final/verify.sh

# 4. Explicitly enable EventBridge schedules after verification
bash deploy/event_alpha_final/deploy.sh --enable-schedules

# 5. Emergency stop / rollback (preserves all S3 snapshots)
bash deploy/event_alpha_final/disable.sh
bash deploy/event_alpha_final/rollback.sh <previous-ecr-image-uri>
```

## Safeguards
- Default mode is `--plan` (no mutations).
- Refuses to overwrite an existing remote DB pointer (`event-alpha-v9-final/state/current.json`).
- Schedules remain `DISABLED` until explicit `--enable-schedules`.
