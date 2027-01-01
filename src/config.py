"""Настройки приложения из .env."""

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class ConfigError(RuntimeError):
    """Конфигурация не позволяет запуститься."""


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: frozenset
    db_path: Path
    log_level: str
    timezone: ZoneInfo
    reminders_enabled: bool
    reminder_tick_seconds: int


def _parse_admin_ids(raw: str) -> frozenset:
    ids = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.add(int(chunk))
        except ValueError as exc:
            raise ConfigError(f"ADMIN_IDS: «{chunk}» не похоже на Telegram-ID") from exc
    return frozenset(ids)


def load_settings(require_token: bool = True) -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if require_token and not token:
        raise ConfigError(
            "BOT_TOKEN не задан. Скопируй .env.example в .env и вставь токен "
            "от @BotFather."
        )

    db_raw = os.getenv("DB_PATH", "data/gusyatnik.db").strip()
    db_path = Path(db_raw)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    tz_name = os.getenv("TIMEZONE", "Europe/Moscow").strip()
    try:
        timezone = ZoneInfo(tz_name)
    except Exception as exc:  # noqa: BLE001 - зона может отсутствовать в системе
        raise ConfigError(f"TIMEZONE: неизвестная зона «{tz_name}»") from exc

    try:
        tick = int(os.getenv("REMINDER_TICK_SECONDS", "600"))
    except ValueError as exc:
        raise ConfigError("REMINDER_TICK_SECONDS должен быть числом") from exc

    level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        level = "INFO"

    return Settings(
        bot_token=token,
        admin_ids=_parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        db_path=db_path,
        log_level=level,
        timezone=timezone,
        reminders_enabled=os.getenv("REMINDERS_ENABLED", "1").strip().lower()
        not in {"0", "false", "no", "off", "нет"},
        reminder_tick_seconds=min(900, max(30, tick)),
    )
