#!/usr/bin/env bash
# Locked scheduled collect for shanghai-social-site.
# Install examples (Asia/Shanghai):
#   15 0 * * *  .../scripts/cron-collect.sh archive
#   30 7,19 * * * .../scripts/cron-collect.sh morning
#   0 8,20 * * * .../scripts/cron-collect.sh day
#   30 8,20 * * * .../scripts/cron-collect.sh platform
#   0 9,21 * * * .../scripts/cron-collect.sh venue
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  PY="$(command -v python3)"
fi
LOG_DIR="${ROOT}/.local/logs"
mkdir -p "$LOG_DIR" "${ROOT}/.local/cache"
SLOT_NAME="${1:-auto}"
STAMP="$(TZ=Asia/Shanghai date +%Y%m%d-%H%M%S)"
LOG="${LOG_DIR}/collect-${SLOT_NAME}-${STAMP}.log"
{
  echo "[$(TZ=Asia/Shanghai date -Iseconds)] start slot=${SLOT_NAME}"
  "$PY" collector/collect.py schedule \
    --cache "${ROOT}/.local/cache" \
    --db "${ROOT}/.local/events.sqlite" \
    --out "${ROOT}/public/catalog.json" \
    --decisions "${ROOT}/public/review-decisions.json" \
    --daily-budget 200 \
    --max-requests 60 \
    --slot "$(TZ=Asia/Shanghai date +%Y-%m-%dT%H:%M)"
  "$PY" collector/collect.py export-board \
    --db "${ROOT}/.local/events.sqlite" \
    --out "${ROOT}/public/catalog.json" \
    --decisions "${ROOT}/public/review-decisions.json" \
    --board "${ROOT}/public/review-board.json"
  "$PY" collector/collect.py verify-upcoming \
    --out "${ROOT}/public/catalog.json"
  "$PY" collector/collect.py acceptance \
    --out "${ROOT}/public/catalog.json"
  echo "[$(TZ=Asia/Shanghai date -Iseconds)] done"
} >>"$LOG" 2>&1
