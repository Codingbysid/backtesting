#!/usr/bin/env bash
# Rollback Lambda function image/config and disable schedules without deleting paper DB snapshots.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
FUNCTION="event-alpha-v9-final-paper"
PREV_IMAGE="${1:-}"

bash "$(dirname "$0")/disable.sh"
if [[ -z "$PREV_IMAGE" ]]; then
  echo "Schedules disabled. To roll back Lambda image, pass: bash $0 <previous-ecr-image-uri>"
  exit 0
fi
aws lambda update-function-code --function-name "$FUNCTION" --region "$REGION" --image-uri "$PREV_IMAGE"
aws lambda wait function-updated --function-name "$FUNCTION" --region "$REGION"
echo "Rolled back $FUNCTION to $PREV_IMAGE (all S3 snapshots preserved)."
