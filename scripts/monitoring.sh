#!/usr/bin/env bash
# Create EduPulse's DigitalOcean monitoring: resource alerts on the Droplets and an uptime check
# on /health with its alerts. Safe to re-run: anything that already exists is left alone.
#
#   ALERT_EMAIL=you@example.com scripts/monitoring.sh            # create what is missing
#   scripts/monitoring.sh --dry-run                               # only say what would be created
#   scripts/monitoring.sh --list                                  # show what is configured now
#
# Needs: doctl logged in to the team's account, python3. Optional: TARGET (default below), TAG.
# The Droplets must carry the tag (default "edupulse") and have Monitoring enabled, which
# cloud-init does at creation (see infra/swarm/README.md, section 8).
set -euo pipefail

TAG=${TAG:-edupulse}
TARGET=${TARGET:-https://138-197-173-188.sslip.io/health}
CHECK_NAME=${CHECK_NAME:-edupulse-health}
REGIONS=${REGIONS:-us_east,us_west,eu_west}
MODE=create
case ${1:-} in
  --dry-run) MODE=dry ;;
  --list) MODE=list ;;
  "") ;;
  *) sed -n '2,11p' "$0" >&2; exit 2 ;;
esac

if [[ $MODE == list ]]; then
  doctl monitoring alert list --format Type,Description,Compare,Value,Window,Tags,Enabled
  doctl monitoring uptime list --format ID,Name,Target,Regions,Enabled
  for id in $(doctl monitoring uptime list --format ID --no-header); do
    doctl monitoring uptime alert list "$id" --format Name,Type,Threshold,Comparison,Period
  done
  exit 0
fi

if [[ $MODE == create && -z ${ALERT_EMAIL:-} ]]; then
  echo "Set ALERT_EMAIL to the address that should receive alerts." >&2
  exit 1
fi

# Existing descriptions and names, one per line, so each item is created only once.
existing_alerts=$(doctl monitoring alert list -o json | python3 -c 'import json,sys; [print(a["description"]) for a in json.load(sys.stdin) or []]')

# Droplet alerts: type, threshold, window, description.
# The nodes have 1 vCPU, so a 1-minute load above 2 means work is queuing.
while IFS='|' read -r type value window description; do
  if grep -qxF "$description" <<<"$existing_alerts"; then
    echo "exists: $description"
  elif [[ $MODE == dry ]]; then
    echo "would create: $description"
  else
    doctl monitoring alert create --type "$type" --compare GreaterThan --value "$value" \
      --window "$window" --tags "$TAG" --description "$description" --emails "$ALERT_EMAIL" >/dev/null
    echo "created: $description"
  fi
done <<EOF
v1/insights/droplet/cpu|80|5m|EduPulse: CPU above 80% for 5 min
v1/insights/droplet/memory_utilization_percent|85|5m|EduPulse: memory above 85% for 5 min
v1/insights/droplet/disk_utilization_percent|80|5m|EduPulse: disk above 80% for 5 min
v1/insights/droplet/load_1|2|10m|EduPulse: 1-min load above 2 for 10 min (1 vCPU nodes)
EOF

# Uptime check on /health. /health also queries PostgreSQL, so a database outage counts as down.
check_id=$(doctl monitoring uptime list -o json | python3 -c '
import json, sys
name = sys.argv[1]
print(next((c["id"] for c in json.load(sys.stdin) or [] if c["name"] == name), ""))' "$CHECK_NAME")
if [[ -n $check_id ]]; then
  echo "exists: uptime check $CHECK_NAME ($TARGET)"
elif [[ $MODE == dry ]]; then
  echo "would create: uptime check $CHECK_NAME on $TARGET from $REGIONS"
else
  check_id=$(doctl monitoring uptime create "$CHECK_NAME" --target "$TARGET" --type https \
    --regions "$REGIONS" --format ID --no-header)
  echo "created: uptime check $CHECK_NAME ($check_id)"
fi

existing_uptime=""
if [[ -n $check_id ]]; then
  existing_uptime=$(doctl monitoring uptime alert list "$check_id" -o json \
    | python3 -c 'import json,sys; [print(a["name"]) for a in json.load(sys.stdin) or []]')
fi

# Uptime alerts: type, comparison, threshold, period, name.
# down: fewer than 1 region succeeds. latency: in ms. ssl_expiry: days left, so it fires when
# certificate renewal has stopped working.
while IFS='|' read -r type comparison threshold period name; do
  if grep -qxF "$name" <<<"$existing_uptime"; then
    echo "exists: $name"
  elif [[ $MODE == dry ]]; then
    echo "would create: $name"
  else
    doctl monitoring uptime alert create "$check_id" --name "$name" --type "$type" \
      --comparison "$comparison" --threshold "$threshold" --period "$period" \
      --emails "$ALERT_EMAIL" >/dev/null
    echo "created: $name"
  fi
done <<EOF
down|less_than|1|2m|EduPulse down
latency|greater_than|1000|5m|EduPulse slow (>1s)
ssl_expiry|less_than|14|2m|EduPulse TLS certificate expires within 14 days
EOF
