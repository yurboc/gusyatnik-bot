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

# Боту нужен Python >= 3.11 (требование aiogram). Берём готовое окружение
# подходящей версии, иначе создаём новое; старое окружение не трогаем.
new_enough() {
  "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null
}

VENV_DIR=""
for candidate in "$APP_DIR/venv" "$APP_DIR"/venv3*; do
  if [[ -x "$candidate/bin/python" ]] && new_enough "$candidate/bin/python"; then
    VENV_DIR="$candidate"
    break
  fi
done

if [[ -z "$VENV_DIR" ]]; then
  PYTHON_BIN="${PYTHON_BIN:-$(command -v python3.12 || command -v python3.11 || command -v python3)}"
  if ! new_enough "$PYTHON_BIN"; then
    echo "!! Нужен Python 3.11+, а $PYTHON_BIN старее. Укажи PYTHON_BIN=/путь/к/python3.12" >&2
    exit 1
  fi
  VENV_DIR="$APP_DIR/venv"
  if [[ -e "$VENV_DIR" ]]; then
    VENV_DIR="$APP_DIR/venv312"
  fi
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi
echo "== Окружение: $VENV_DIR"
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

if [[ ! -f "$APP_DIR/.env" ]]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
  echo "!! Создан $APP_DIR/.env — впиши BOT_TOKEN и ADMIN_IDS и перезапусти сервис"
fi

mkdir -p "$APP_DIR/data"
chmod 700 "$APP_DIR/data"

mkdir -p "$(dirname "$UNIT_PATH")"
sed -e "s|__VENV__|$VENV_DIR|g" -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" \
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
  chown -R "$RUN_USER":"$RUN_USER" "$VENV_DIR" 2>/dev/null || true
  chmod 644 "$UNIT_PATH"
  systemctl daemon-reload
  systemctl enable --now "$SERVICE_NAME"
  echo "== Готово. Статус: systemctl status $SERVICE_NAME"
  echo "== Логи:  journalctl -u $SERVICE_NAME -f"
fi
