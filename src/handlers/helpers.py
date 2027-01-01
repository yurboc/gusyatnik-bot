"""Общие помощники хендлеров: права, поиск игры, форматирование."""

from __future__ import annotations

from typing import List, Optional, Tuple

from aiogram.types import ForceReply, Message

from config import Settings
from const import text as T
from db.repositories import GameRepository
from domain.models import Game, format_datetime


def is_admin(game: Game, user_id: int, settings: Settings) -> bool:
    return user_id == game.created_by or user_id in settings.admin_ids


def game_details(game: Game, tz) -> str:
    parts = []
    if game.budget:
        parts.append(T.GAME_DETAILS_BUDGET.format(budget=T.e(game.budget)))
    if game.event_at:
        parts.append(
            T.GAME_DETAILS_EVENT.format(event_at=format_datetime(game.event_at, tz))
        )
    if game.reg_deadline:
        parts.append(
            T.GAME_DETAILS_DEADLINE.format(
                reg_deadline=format_datetime(game.reg_deadline, tz)
            )
        )
    return "".join(parts)


def split_game_arg(args: str) -> Tuple[Optional[int], str]:
    """Разбирает аргументы команды: номер игры — только как «#N».

    Всё остальное считается полезной нагрузкой команды, чтобы user_id
    и прочие числа не принимались за id игры.
    """
    raw = (args or "").strip()
    if raw.startswith("#"):
        head, _, rest = raw[1:].partition(" ")
        if head.isdigit():
            return int(head), rest.strip()
    return None, raw


async def resolve_game(
    message: Message,
    repo: GameRepository,
    settings: Settings,
    explicit_id: Optional[int] = None,
    allow_inactive: bool = False,
) -> Optional[Game]:
    """Игра для админ-команды.

    - `#N` — конкретная игра (нужны права организатора);
    - в группе — только активная игра этого чата;
    - в личке — единственная активная игра организатора; если активных нет
      и `allow_inactive`, берётся последняя (для /close, /purge и т. п.).
    """
    user_id = message.from_user.id if message.from_user else 0
    if explicit_id is not None:
        game = await repo.get_game(explicit_id)
        if game is None or not is_admin(game, user_id, settings):
            return None
        return game

    if message.chat.type != "private":
        return await repo.active_game_in_chat(message.chat.id)

    active = await repo.active_games_of_admin(user_id)
    if len(active) == 1:
        return active[0]
    if not active and allow_inactive:
        return await repo.last_game_of_admin(user_id)
    return None


def split_message(text: str, limit: int = 4000) -> List[str]:
    """Режет длинный текст на части по строкам (лимит Telegram — 4096)."""
    if len(text) <= limit:
        return [text]
    parts: List[str] = []
    current = ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 <= limit:
            current = f"{current}\n{line}" if current else line
        else:
            if current:
                parts.append(current)
            while len(line) > limit:
                parts.append(line[:limit])
                line = line[limit:]
            current = line
    if current:
        parts.append(current)
    return parts


async def answer_long(message: Message, text: str) -> None:
    for chunk in split_message(text):
        await message.answer(chunk)


def dialog_reply_markup(message: Message) -> Optional[ForceReply]:
    """В группе просим отвечать именно на сообщение бота (ForceReply).

    При privacy mode обычный текст в группе бот не видит, а ответ на своё
    сообщение Telegram доставляет даже без права читать все сообщения.
    selective=True — клавиатуру видит только тот, кто вызвал команду.
    """
    if message.chat.type == "private":
        return None
    return ForceReply(selective=True, input_field_placeholder="Ответ боту")
