#!/usr/bin/env bash
# macOS LaunchAgent installer (preferred over crontab on Darwin).
# Usage: scripts/install-launchd.sh
# Remove: scripts/install-launchd.sh --remove
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL=com.shanghai.social.collect
DEST="$HOME/Library/LaunchAgents/${LABEL}.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/.local/logs"

if [[ "${1:-}" == "--remove" ]]; then
  launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
  rm -f "$DEST"
  echo "Removed LaunchAgent ${LABEL}"
  exit 0
fi

sed "s|__ROOT__|${ROOT}|g" "$ROOT/scripts/com.shanghai.social.collect.plist.template" >"$DEST"
launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
launchctl enable "gui/$(id -u)/${LABEL}"
echo "Installed LaunchAgent: $DEST"
echo "Check: launchctl print gui/$(id -u)/${LABEL} | head"
