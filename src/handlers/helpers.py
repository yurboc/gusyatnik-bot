"""Общие помощники хендлеров: права, поиск игры, форматирование."""

from __future__ import annotations

import re
from typing import Optional, Tuple

from aiogram.types import ForceReply, Message

from config import Settings
from const import text as T
from db.repositories import GameRepository
from domain.models import Game, format_datetime
from domain.textsplit import split_message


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


_GAME_ARG = re.compile(r"#(\d{1,9})(?:\s+(.*))?", flags=re.S)
_ONLY_GAME = re.compile(r"#?(\d{1,9})")


def split_game_arg(args: str) -> Tuple[Optional[int], str]:
    """Для команд с данными: номер игры — только «#N», остальное — данные.

    Так user_id и прочие числа не принимаются за номер игры.
    """
    raw = (args or "").strip()
    match = _GAME_ARG.fullmatch(raw)
    if match:
        return int(match.group(1)), (match.group(2) or "").strip()
    return None, raw


def parse_game_only(args: str) -> Tuple[Optional[int], bool]:
    """Для команд без данных: «», «3» или «#3». Возвращает (номер, корректно ли)."""
    raw = (args or "").strip()
    if not raw:
        return None, True
    match = _ONLY_GAME.fullmatch(raw)
    return (int(match.group(1)), True) if match else (None, False)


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


async def answer_long(message: Message, text: str) -> None:
    for chunk in split_message(text):
        await message.answer(chunk)


async def prompt(message: Message, text: str) -> None:
    """Вопрос диалога /newgame.

    В группе при privacy mode бот видит только ответы на свои сообщения.
    ForceReply(selective=True) действует на автора сообщения, на которое бот
    отвечает, поэтому вопрос обязательно шлётся через reply.
    """
    if message.chat.type == "private":
        await message.answer(text)
        return
    await message.reply(
        text,
        reply_markup=ForceReply(selective=True, input_field_placeholder="Ответ боту"),
    )
