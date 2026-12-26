#!/usr/bin/env bash
# Disable all Event Alpha V9.0 Final EventBridge schedules immediately (leaves DB intact).
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
for NAME in \
  event-alpha-v9-final-settle-0945 \
  event-alpha-v9-final-settle-retry-1015 \
  event-alpha-v9-final-daily-1635 \
  event-alpha-v9-final-reconcile-1700; do
  if aws scheduler get-schedule --name "$NAME" --region "$REGION" >/tmp/ea_dis.json 2>/dev/null; then
    python3 -c "
import json
d = json.load(open('/tmp/ea_dis.json'))
for k in ('Arn','CreationDate','LastModificationDate','Name'):
    d.pop(k, None)
d['State'] = 'DISABLED'
json.dump(d, open('/tmp/ea_dis_upd.json','w'))
"
    aws scheduler update-schedule --name "$NAME" --region "$REGION" --cli-input-json file:///tmp/ea_dis_upd.json >/dev/null
    echo "DISABLED: $NAME"
  else
    echo "NOT_FOUND: $NAME"
  fi
done
rm -f /tmp/ea_dis.json /tmp/ea_dis_upd.json
