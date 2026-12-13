#!/usr/bin/env bash
# Резервная копия базы бота. Кладёт снимок в backups/ и хранит 14 последних.
#
#   deploy/backup.sh
#   crontab: 0 4 * * * /home/user/gusyatnik-bot/deploy/backup.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="${APP_DIR}/data/gusyatnik.db"
DEST="${APP_DIR}/backups"
KEEP="${KEEP:-14}"

if [[ ! -f "$DB" ]]; then
  echo "Нет базы ${DB} — бэкапить нечего"
  exit 0
fi

mkdir -p "$DEST"
STAMP="$(date +%Y-%m-%d-%H%M)"
OUT="${DEST}/gusyatnik-${STAMP}.db"

if command -v sqlite3 >/dev/null 2>&1; then
  # Онлайн-бэкап: безопасно при работающем боте (WAL).
  sqlite3 "$DB" ".backup '${OUT}'"
else
  cp "$DB" "$OUT"
  [[ -f "${DB}-wal" ]] && cp "${DB}-wal" "${OUT}-wal"
  echo "sqlite3 не найден — сделана холодная копия, проверь целостность"
fi

# Ротация: оставляем последние $KEEP снимков
ls -1t "${DEST}"/gusyatnik-*.db 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
  rm -f "$old" "$old-wal" "$old-shm"
done

echo "$(date '+%F %T') backup: ${OUT} ($(du -h "$OUT" | cut -f1))"
