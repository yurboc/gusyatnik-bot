"""Применяет к боту название, краткое и полное описание.

Запуск: cd src && python ../deploy/setup_bot.py
Токен берётся из ../.env. Аватарку Bot API менять не умеет — её ставит
организатор через @BotFather (/setuserpic).
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ENV = BASE / ".env"

NAME = "Гусятник"

SHORT = (
    "Тайный Санта для турклуба: честная жеребьёвка, пожелания "
    "и анонимные записки."
)

DESCRIPTION = (
    "Гусятник — тайный Санта для турклуба.\n\n"
    "Организатор создаёт игру в чате клуба (/newgame), участники открывают "
    "бота в личке и оставляют пожелания — их увидит только даритель. Бот "
    "проводит жеребьёвку и присылает каждому имя получателя.\n\n"
    "До вручения даритель анонимен: можно спросить получателя (/ask), "
    "намекнуть своему дарителю (/hint), отметить подарок (/received), "
    "раскрыться (/reveal) и поблагодарить в чат (/thanks)."
)


def load_token() -> str:
    for line in ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("BOT_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("BOT_TOKEN не найден в .env")


def call(token: str, method: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        return json.load(exc)


def main() -> int:
    for label, value, limit in (
        ("name", NAME, 64),
        ("short", SHORT, 120),
        ("description", DESCRIPTION, 512),
    ):
        if len(value) > limit:
            print(f"!! {label}: {len(value)} символов, лимит {limit}")
            return 1
        print(f"{label}: {len(value)}/{limit}")

    token = load_token()
    for method, payload in (
        ("setMyName", {"name": NAME}),
        ("setMyShortDescription", {"short_description": SHORT}),
        ("setMyDescription", {"description": DESCRIPTION}),
    ):
        result = call(token, method, payload)
        print(method, "->", result.get("ok"), result.get("description", ""))
        if not result.get("ok"):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
