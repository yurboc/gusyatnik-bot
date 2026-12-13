"""Общие помощники хендлеров: права, поиск игры, форматирование."""

from __future__ import annotations

from typing import Optional

from aiogram.types import Message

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


async def resolve_game(
    message: Message,
    repo: GameRepository,
    settings: Settings,
    explicit_id: Optional[str] = None,
) -> Optional[Game]:
    """Игра, с которой работает админ: по id, по чату или последняя своя."""
    user_id = message.from_user.id if message.from_user else 0
    explicit_id = (explicit_id or "").strip()
    if explicit_id:
        if not explicit_id.isdigit():
            return None
        game = await repo.get_game(int(explicit_id))
        if game is None or not is_admin(game, user_id, settings):
            return None
        return game

    if message.chat.type != "private":
        game = await repo.active_game_in_chat(message.chat.id)
        if game is not None:
            return game
        return await repo.last_game_of_admin(user_id)

    return await repo.last_game_of_admin(user_id)


def dm_chat_id(message: Message) -> int:
    return message.from_user.id if message.from_user else message.chat.id
