#!/usr/bin/env bash
# Read-only verification script for isolated Event Alpha V9.0 Final AWS deployment.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
FUNCTION="event-alpha-v9-final-paper"
BUCKET="event-alpha-v9-final-${ACCOUNT}"
PREFIX="event-alpha-v9-final/"

echo "=== Verifying Event Alpha V9.0 Final ($ACCOUNT / $REGION) ==="
aws s3api head-object --bucket "$BUCKET" --key "${PREFIX}state/current.json"
aws lambda get-function --function-name "$FUNCTION" --region "$REGION" \
  --query 'Configuration.{Name:FunctionName,State:State,Runtime:PackageType,LastModified:LastModified}'
aws lambda invoke --function-name "$FUNCTION" --region "$REGION" \
  --payload '{"phase":"status"}' --cli-binary-format raw-in-base64-out /tmp/ea_v104_verify.json >/dev/null
cat /tmp/ea_v104_verify.json
echo ""
rm -f /tmp/ea_v104_verify.json
