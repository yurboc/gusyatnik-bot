#!/usr/bin/env bash
# Установка бота: venv → зависимости → .env → systemd-сервис.
#
#   sudo deploy/install.sh          # системный юнит в /etc/systemd/system
#   deploy/install.sh --user        # пользовательский юнит (~/.config/systemd/user)
#
# Пользовательский режим требует включённого lingering:
#   sudo loginctl enable-linger "$USER"
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"
SERVICE_NAME="gusyatnik-bot"
MODE="system"

if [[ "${1:-}" == "--user" || $EUID -ne 0 ]]; then
  MODE="user"
fi

if [[ "$MODE" == "system" ]]; then
  UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
else
  UNIT_PATH="${HOME}/.config/systemd/user/${SERVICE_NAME}.service"
fi

echo "== Каталог: $APP_DIR (пользователь $RUN_USER, режим: $MODE)"

PYTHON_BIN="${PYTHON_BIN:-$(command -v python3.12 || command -v python3.11 || command -v python3)}"
if [[ ! -d "$APP_DIR/venv" ]]; then
  "$PYTHON_BIN" -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

if [[ ! -f "$APP_DIR/.env" ]]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo "!! Создан $APP_DIR/.env — впиши BOT_TOKEN и ADMIN_IDS и перезапусти сервис"
fi

mkdir -p "$APP_DIR/data"

mkdir -p "$(dirname "$UNIT_PATH")"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" \
  "$APP_DIR/deploy/gusyatnik-bot.service.template" > "$UNIT_PATH"

if [[ "$MODE" == "user" ]]; then
  # В пользовательских юнитах строка User= запрещена.
  sed -i '/^User=/d' "$UNIT_PATH"
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE_NAME"
  echo "== Готово. Статус: systemctl --user status $SERVICE_NAME"
  echo "== Логи:  journalctl --user -u $SERVICE_NAME -f"
else
  chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR/data"
  chown "$RUN_USER":"$RUN_USER" "$APP_DIR/.env" 2>/dev/null || true
  chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR/venv" 2>/dev/null || true
  chmod 644 "$UNIT_PATH"
  systemctl daemon-reload
  systemctl enable --now "$SERVICE_NAME"
  echo "== Готово. Статус: systemctl status $SERVICE_NAME"
  echo "== Логи:  journalctl -u $SERVICE_NAME -f"
fi
