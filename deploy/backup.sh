#!/usr/bin/env bash
# Резервная копия базы бота. Оставляет 14 последних снимков.
#
#   deploy/backup.sh
#   cron: 0 4 * * * cd /path/to/gusyatnik-bot && ./deploy/backup.sh >> logs/backup.log 2>&1
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEEP="${KEEP:-14}"

mkdir -p "$APP_DIR/logs"

# Python-скрипт снимает копию через sqlite3.backup: она согласована даже при
# работающем боте (WAL), в отличие от cp, и не требует CLI sqlite3.
exec python3 "$APP_DIR/deploy/backup.py" --keep "$KEEP"
