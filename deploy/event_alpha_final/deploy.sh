#!/usr/bin/env bash
# One-command AWS deployment script for isolated Event Alpha V9.0 Final Paper Account.
# Defaults strictly to --plan (non-mutating dry-run). NEVER touches CCFA resources.
set -euo pipefail

MODE="plan"
for arg in "$@"; do
  case "$arg" in
    --plan) MODE="plan" ;;
    --apply) MODE="apply" ;;
    --enable-schedules) MODE="enable-schedules" ;;
    *) echo "Unknown flag: $arg (expected --plan | --apply | --enable-schedules)" >&2; exit 2 ;;
  esac
done

ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
REGION="${AWS_REGION:-us-east-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
FUNCTION="event-alpha-v9-final-paper"
REPO="event-alpha-v9-final-paper"
BUCKET="event-alpha-v9-final-${ACCOUNT}"
PREFIX="event-alpha-v9-final/"
LAMBDA_ROLE="event-alpha-v9-final-lambda"
SCHEDULER_ROLE="event-alpha-v9-final-scheduler"
DB_NAME="event_alpha_v9_final.sqlite"
IMAGE="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${REPO}:v104"
ARCHIVE="$ROOT/outputs/event_alpha_final/release_bundle_v104.tar.xz"
CHECKSUM_FILE="$ROOT/outputs/event_alpha_final/release_bundle_v104.sha256"
POINTER_KEY="${PREFIX}state/current.json"

echo "=== Event Alpha V9.0 Final — Deployment ($MODE) ==="
echo "Target AWS Account : $ACCOUNT"
echo "Target AWS Region  : $REGION"
echo "Function           : $FUNCTION"
echo "ECR Repository     : $REPO"
echo "S3 Bucket          : $BUCKET"
echo "S3 Prefix          : $PREFIX"
echo "Account ID         : EVENT_ALPHA_V9_FINAL"
echo "Database           : $DB_NAME"
echo "CCFA Isolation     : GUARANTEED (us-gulf-paper* and paper_trading.db untouched)"

# Verify bundle checksum before any action
if [[ -f "$ARCHIVE" && -f "$CHECKSUM_FILE" ]]; then
  (cd "$(dirname "$ARCHIVE")" && shasum -a 256 -c "$(basename "$CHECKSUM_FILE")")
  echo "Bundle Checksum    : VERIFIED"
else
  echo "Bundle Checksum    : MISSING ($ARCHIVE)"
  if [[ "$MODE" != "plan" ]]; then
    exit 1
  fi
fi

# Read-only existence checks
echo "--- Existing Resource Detection (read-only) ---"
if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  echo "S3 Bucket          : EXISTS ($BUCKET)"
  if aws s3api head-object --bucket "$BUCKET" --key "$POINTER_KEY" >/dev/null 2>&1; then
    echo "Remote Paper State : EXISTS (will be PRESERVED; never overwritten)"
  else
    echo "Remote Paper State : ABSENT (initial seed allowed on --apply)"
  fi
else
  echo "S3 Bucket          : ABSENT (would create $BUCKET)"
fi
aws ecr describe-repositories --repository-names "$REPO" --region "$REGION" >/dev/null 2>&1 \
  && echo "ECR Repo           : EXISTS ($REPO)" || echo "ECR Repo           : ABSENT (would create $REPO)"
aws lambda get-function --function-name "$FUNCTION" --region "$REGION" >/dev/null 2>&1 \
  && echo "Lambda Function    : EXISTS ($FUNCTION)" || echo "Lambda Function    : ABSENT (would create $FUNCTION)"

if [[ "$MODE" == "plan" ]]; then
  echo "--- Planned Resources (NO CHANGES MADE) ---"
  echo "1. S3 bucket $BUCKET (versioning ON, public access blocked)"
  echo "2. ECR repository $REPO (scan-on-push ON)"
  echo "3. Lambda image build & push: $IMAGE (linux/arm64)"
  echo "4. IAM roles: $LAMBDA_ROLE, $SCHEDULER_ROLE (scoped to $PREFIX only)"
  echo "5. Lambda function: $FUNCTION (timeout 300s, memory 1024MB, env EVENT_ALPHA_BUCKET=$BUCKET)"
  echo "6. Initial DB seed ONLY if $POINTER_KEY does not exist"
  echo "7. EventBridge schedules (ALL CREATED DISABLED):"
  echo "   - event-alpha-v9-final-settle-0945       (09:45 America/New_York)"
  echo "   - event-alpha-v9-final-settle-retry-1015 (10:15 America/New_York)"
  echo "   - event-alpha-v9-final-daily-1635        (16:35 America/New_York)"
  echo "   - event-alpha-v9-final-reconcile-1700    (17:00 America/New_York)"
  echo "Plan complete. Zero AWS mutations performed."
  exit 0
fi

if [[ "$MODE" == "enable-schedules" ]]; then
  echo "Enabling EventBridge schedules for $FUNCTION..."
  for NAME in \
    event-alpha-v9-final-settle-0945 \
    event-alpha-v9-final-settle-retry-1015 \
    event-alpha-v9-final-daily-1635 \
    event-alpha-v9-final-reconcile-1700; do
    aws scheduler get-schedule --name "$NAME" --region "$REGION" >/tmp/ea_sched.json
    python3 -c "
import json
d = json.load(open('/tmp/ea_sched.json'))
for k in ('Arn','CreationDate','LastModificationDate','Name'):
    d.pop(k, None)
d['State'] = 'ENABLED'
json.dump(d, open('/tmp/ea_sched_upd.json','w'))
"
    aws scheduler update-schedule --name "$NAME" --region "$REGION" --cli-input-json file:///tmp/ea_sched_upd.json >/dev/null
    echo "  ENABLED: $NAME"
  done
  rm -f /tmp/ea_sched.json /tmp/ea_sched_upd.json
  exit 0
fi

# --apply path (explicit user invocation only)
aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1 \
  || aws s3api create-bucket --bucket "$BUCKET" --region "$REGION"
aws s3api put-public-access-block --bucket "$BUCKET" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled

# Upload release bundle + manifest (never embeds SQLite)
aws s3 cp "$ARCHIVE" "s3://${BUCKET}/${PREFIX}bundles/release_bundle_v104.tar.xz"
aws s3 cp "$ROOT/outputs/event_alpha_final/release_bundle_v104.manifest.json" "s3://${BUCKET}/${PREFIX}bundles/release_bundle_v104.manifest.json"

# Never overwrite an existing remote paper DB
if ! aws s3api head-object --bucket "$BUCKET" --key "$POINTER_KEY" >/dev/null 2>&1; then
  if [[ -f "$ROOT/data/$DB_NAME" ]]; then
    python3 -c "
import boto3
from pathlib import Path
from deploy.event_alpha_final.persist import S3StateStore, seed_initial_snapshot
store = S3StateStore(boto3.client('s3', region_name='$REGION'), bucket='$BUCKET', prefix='$PREFIX')
res = seed_initial_snapshot(store, Path('$ROOT/data/$DB_NAME'), run_id='initial-seed-v104')
print('SEEDED:', res['snapshot_key'], res['sha256'])
"
  else
    echo "ERROR: Local DB $ROOT/data/$DB_NAME not found for initial seed." >&2
    exit 1
  fi
else
  echo "Remote paper DB already exists at s3://${BUCKET}/${POINTER_KEY}; preserving untouched."
fi

aws ecr describe-repositories --repository-names "$REPO" --region "$REGION" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "$REPO" --region "$REGION" \
       --image-scanning-configuration scanOnPush=true >/dev/null

aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
docker build --platform linux/arm64 -f "$ROOT/deploy/event_alpha_final/Dockerfile" -t "$IMAGE" "$ROOT"
docker push "$IMAGE"

echo "Apply step complete. Create/update Lambda & DISABLED schedules in AWS, then run verify.sh."
