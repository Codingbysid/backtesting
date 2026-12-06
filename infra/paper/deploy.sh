#!/bin/sh
# Build the paper-trader image, store its book in S3, and schedule a weekday run.
set -eu

REGION="${AWS_REGION:-us-east-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="us-gulf-paper-${ACCOUNT}"
REPO="us-gulf-paper"
FUNCTION="us-gulf-paper-daily"
LAMBDA_ROLE="us-gulf-paper-lambda"
SCHEDULER_ROLE="us-gulf-paper-scheduler"
SCHEDULE="us-gulf-paper-weekday-2135utc"
ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"
IMAGE="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${REPO}:latest"

aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null \
  || aws s3api create-bucket --bucket "$BUCKET" --region "$REGION"
aws s3api put-public-access-block --bucket "$BUCKET" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# Seed S3 state only if absent so redeploys never clobber live paper state.
aws s3api head-object --bucket "$BUCKET" --key "state/data/paper_trading.db" >/dev/null 2>&1 \
  || aws s3 cp "$ROOT/data/paper_trading.db" "s3://${BUCKET}/state/data/paper_trading.db"
aws s3api head-object --bucket "$BUCKET" --key "state/data/market_ohlcv_gulf.csv" >/dev/null 2>&1 \
  || aws s3 cp "$ROOT/data/market_ohlcv_gulf.csv" "s3://${BUCKET}/state/data/market_ohlcv_gulf.csv"
aws s3api head-object --bucket "$BUCKET" --key "state/outputs/osint_us_gulf_5y.parquet" >/dev/null 2>&1 \
  || aws s3 cp "$ROOT/outputs/osint_us_gulf_5y.parquet" "s3://${BUCKET}/state/outputs/osint_us_gulf_5y.parquet"

aws ecr describe-repositories --repository-names "$REPO" --region "$REGION" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "$REPO" --region "$REGION" \
       --image-scanning-configuration scanOnPush=true >/dev/null

aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"

docker build --platform linux/arm64 -f "$ROOT/infra/paper/Dockerfile" -t "$IMAGE" "$ROOT"
docker push "$IMAGE"

LAMBDA_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
SCHEDULER_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

aws iam get-role --role-name "$LAMBDA_ROLE" >/dev/null 2>&1 \
  || aws iam create-role --role-name "$LAMBDA_ROLE" --assume-role-policy-document "$LAMBDA_TRUST" >/dev/null
aws iam get-role --role-name "$SCHEDULER_ROLE" >/dev/null 2>&1 \
  || aws iam create-role --role-name "$SCHEDULER_ROLE" --assume-role-policy-document "$SCHEDULER_TRUST" >/dev/null

aws iam attach-role-policy --role-name "$LAMBDA_ROLE" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam put-role-policy --role-name "$LAMBDA_ROLE" --policy-name UsGulfPaperS3 \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:PutObject\"],\"Resource\":\"arn:aws:s3:::${BUCKET}/*\"},{\"Effect\":\"Allow\",\"Action\":[\"s3:ListBucket\"],\"Resource\":\"arn:aws:s3:::${BUCKET}\"}]}"
aws iam put-role-policy --role-name "$SCHEDULER_ROLE" --policy-name InvokeUsGulfPaper \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"lambda:InvokeFunction\",\"Resource\":\"arn:aws:lambda:${REGION}:${ACCOUNT}:function:${FUNCTION}\"}]}"

LAMBDA_ARN="arn:aws:iam::${ACCOUNT}:role/${LAMBDA_ROLE}"
# New roles can take a few seconds before Lambda will accept them.
sleep 10

if aws lambda get-function --function-name "$FUNCTION" --region "$REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION" --region "$REGION" --image-uri "$IMAGE" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION" --region "$REGION" \
    --timeout 180 --memory-size 1024 \
    --environment "Variables={PAPER_BUCKET=${BUCKET},PAPER_PREFIX=state}" >/dev/null
else
  aws lambda create-function --function-name "$FUNCTION" --region "$REGION" \
    --package-type Image --code "ImageUri=${IMAGE}" --role "$LAMBDA_ARN" \
    --architectures arm64 --timeout 180 --memory-size 1024 \
    --environment "Variables={PAPER_BUCKET=${BUCKET},PAPER_PREFIX=state}" >/dev/null
fi
aws lambda wait function-updated --function-name "$FUNCTION" --region "$REGION" || \
  aws lambda wait function-active --function-name "$FUNCTION" --region "$REGION"

FUNCTION_ARN="arn:aws:lambda:${REGION}:${ACCOUNT}:function:${FUNCTION}"
aws lambda add-permission --function-name "$FUNCTION" --region "$REGION" \
  --statement-id scheduler-invoke --action lambda:InvokeFunction \
  --principal scheduler.amazonaws.com \
  --source-arn "arn:aws:scheduler:${REGION}:${ACCOUNT}:schedule/default/${SCHEDULE}" \
  >/dev/null 2>&1 || true

TARGET="{\"Arn\":\"${FUNCTION_ARN}\",\"RoleArn\":\"arn:aws:iam::${ACCOUNT}:role/${SCHEDULER_ROLE}\",\"RetryPolicy\":{\"MaximumEventAgeInSeconds\":3600,\"MaximumRetryAttempts\":2}}"
if aws scheduler get-schedule --name "$SCHEDULE" --region "$REGION" >/dev/null 2>&1; then
  aws scheduler update-schedule --name "$SCHEDULE" --region "$REGION" \
    --schedule-expression "cron(35 21 ? * MON-FRI *)" --schedule-expression-timezone UTC \
    --flexible-time-window '{"Mode":"OFF"}' --target "$TARGET" --state ENABLED >/dev/null
else
  aws scheduler create-schedule --name "$SCHEDULE" --region "$REGION" \
    --schedule-expression "cron(35 21 ? * MON-FRI *)" --schedule-expression-timezone UTC \
    --flexible-time-window '{"Mode":"OFF"}' --target "$TARGET" --state ENABLED >/dev/null
fi

echo "Deployed ${FUNCTION}"
echo "Bucket s3://${BUCKET}/state/"
echo "Schedule ${SCHEDULE}: 21:35 UTC, Monday-Friday"
