#!/usr/bin/env bash
# Резервная копия базы бота: локально (14 снимков) + копия на второй сервер.
#
#   deploy/backup.sh
#   cron: 0 4 * * * cd /path/to/gusyatnik-bot && ./deploy/backup.sh >> logs/backup.log 2>&1
#
# Адрес второго сервера в репозиторий не кладётся: он берётся из
# deploy/backup.env (см. backup.env.example) или из переменных окружения.
# Без REMOTE_HOST копия остаётся только локальной.
set -euo pipefail
umask 077

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$APP_DIR/deploy/backup.env" ]]; then
  # shellcheck source=/dev/null
  source "$APP_DIR/deploy/backup.env"
fi
KEEP="${KEEP:-14}"
REMOTE_HOST="${REMOTE_HOST:-}"
REMOTE_USER="${REMOTE_USER:-$(id -un)}"
REMOTE_DIR="${REMOTE_DIR:-gusyatnik-backups}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_rsa}"
OFFSITE="${OFFSITE:-1}"

mkdir -p "$APP_DIR/logs"

# Python-скрипт снимает копию через sqlite3.backup: она согласована даже при
# работающем боте (WAL), в отличие от cp, и не требует CLI sqlite3.
python3 "$APP_DIR/deploy/backup.py" --keep "$KEEP"

if [[ "$OFFSITE" == "0" || -z "$REMOTE_HOST" ]]; then
  echo "$(date '+%F %T') offsite: не настроен, копия только локальная"
  exit 0
fi

NEWEST="$(ls -1t "$APP_DIR"/backups/gusyatnik-*.db | head -n 1)"
SSH_OPTS=(-i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=15
          -o UserKnownHostsFile="$HOME/.ssh/known_hosts")

# Копия вне сервера: если второй сервер недоступен, локальный бэкап уже есть,
# но скрипт завершится с ошибкой, чтобы сбой был виден в logs/backup.log.
if scp -q "${SSH_OPTS[@]}" "$NEWEST" "$REMOTE_USER@$REMOTE_HOST:$REMOTE_DIR/"; then
  ssh "${SSH_OPTS[@]}" "$REMOTE_USER@$REMOTE_HOST" \
    "ls -1t '$REMOTE_DIR'/gusyatnik-*.db 2>/dev/null | tail -n +\$(( $KEEP + 1 )) | xargs -r rm -f"
  echo "$(date '+%F %T') offsite: $REMOTE_USER@$REMOTE_HOST:$REMOTE_DIR/$(basename "$NEWEST")"
else
  echo "$(date '+%F %T') offsite FAILED: $REMOTE_USER@$REMOTE_HOST" >&2
  exit 1
fi
