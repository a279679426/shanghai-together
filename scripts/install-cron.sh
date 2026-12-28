#!/usr/bin/env bash
# Install Asia/Shanghai crontab entries for shanghai-social-site.
# Usage: scripts/install-cron.sh
# Remove: scripts/install-cron.sh --remove
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MARKER="# shanghai-social-site-collect"
COLLECT="$ROOT/scripts/cron-collect.sh"
PY="${ROOT}/.venv/bin/python"
[[ -x "$PY" ]] || PY="$(command -v python3)"

remove_block() {
  crontab -l 2>/dev/null | awk -v m="$MARKER" '
    $0 ~ m" BEGIN" {skip=1; next}
    $0 ~ m" END" {skip=0; next}
    !skip {print}
  ' | crontab - || true
}

if [[ "${1:-}" == "--remove" ]]; then
  remove_block
  echo "Removed shanghai-social-site cron block (if present)."
  exit 0
fi

remove_block
TMP="$(mktemp)"
{
  crontab -l 2>/dev/null || true
  cat <<EOF
$MARKER BEGIN
# Times are interpreted by local cron; set TZ if needed.
15 0 * * * TZ=Asia/Shanghai $COLLECT archive >>$ROOT/.local/logs/cron-wrapper.log 2>&1
30 7,19 * * * TZ=Asia/Shanghai $COLLECT morning >>$ROOT/.local/logs/cron-wrapper.log 2>&1
0 8,20 * * * TZ=Asia/Shanghai $COLLECT day >>$ROOT/.local/logs/cron-wrapper.log 2>&1
30 8,20 * * * TZ=Asia/Shanghai $COLLECT platform >>$ROOT/.local/logs/cron-wrapper.log 2>&1
0 9,15,21 * * * TZ=Asia/Shanghai $COLLECT venue >>$ROOT/.local/logs/cron-wrapper.log 2>&1
20 0 * * * TZ=Asia/Shanghai $PY $ROOT/collector/collect.py cleanup-cache --days 7 >>$ROOT/.local/logs/cron-wrapper.log 2>&1
25 9,15,21 * * * TZ=Asia/Shanghai $PY $ROOT/collector/collect.py verify-upcoming >>$ROOT/.local/logs/cron-wrapper.log 2>&1
$MARKER END
EOF
} >"$TMP"
crontab "$TMP"
rm -f "$TMP"
echo "Installed cron block. Logs: $ROOT/.local/logs/"
echo "Verify with: crontab -l | sed -n '/shanghai-social-site-collect/,+20p'"
