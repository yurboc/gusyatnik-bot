#!/usr/bin/env bash
# Установка бота на сервер: venv → зависимости → .env → systemd-сервис.
# Запускать из корня репозитория: sudo deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"
SERVICE_NAME="gusyatnik-bot"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ $EUID -ne 0 ]]; then
  echo "Нужен root: sudo deploy/install.sh" >&2
  exit 1
fi

echo "== Каталог: $APP_DIR (пользователь $RUN_USER)"

if [[ ! -d "$APP_DIR/venv" ]]; then
  python3 -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

if [[ ! -f "$APP_DIR/.env" ]]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chown "$RUN_USER":"$RUN_USER" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo "!! Создан $APP_DIR/.env — впиши BOT_TOKEN и ADMIN_IDS, потом перезапусти:"
  echo "   sudo systemctl restart $SERVICE_NAME"
fi

mkdir -p "$APP_DIR/data"
chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR/data"

sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" \
  "$APP_DIR/deploy/gusyatnik-bot.service.template" > "$UNIT_PATH"
chmod 644 "$UNIT_PATH"

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"

echo "== Готово. Статус: systemctl status $SERVICE_NAME"
echo "== Логи:  journalctl -u $SERVICE_NAME -f"
