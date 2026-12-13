"""Регистрация в игре, пожелания, выход."""

from __future__ import annotations

import logging
from typing import Optional

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import Settings
from const import text as T
from const.limits import MAX_ABOUT, MAX_WISHES, STATUS_REGISTRATION
from const.states import Wishes
from domain.models import Game, Participant
from services.game_service import GameService, JoinStatus

logger = logging.getLogger(__name__)
router = Router(name=__name__)


def dialog_input(message: Message) -> bool:
    """Пропускает обычный текст и /skip, но не чужие команды."""
    text = (message.text or "").strip()
    if not text.startswith("/"):
        return True
    return text.split()[0].lower() == "/skip"


async def join_by_code(message: Message, service: GameService, code: str) -> None:
    user = message.from_user
    if user is None:
        return
    code = (code or "").strip().upper()
    if not code:
        await message.answer(T.JOIN_NOT_FOUND)
        return

    result = await service.join(code, user.id, user.full_name, user.username)
    if result.status is JoinStatus.NOT_FOUND:
        await message.answer(T.JOIN_NOT_FOUND)
        return
    game = result.game
    assert game is not None
    if result.status is JoinStatus.CLOSED:
        await message.answer(T.JOIN_CLOSED.format(title=T.e(game.title)))
        return
    if result.status is JoinStatus.FULL:
        await message.answer("В игре уже максимум участников.")
        return
    if result.status is JoinStatus.ALREADY:
        await message.answer(T.JOIN_ALREADY.format(title=T.e(game.title)))
        return
    await message.answer(T.JOIN_OK.format(title=T.e(game.title), count=result.count))


async def _bot_link(message: Message) -> str:
    username = message.bot.username if message.bot else ""
    if not username:
        me = await message.bot.me()
        username = me.username or ""
    return f"https://t.me/{username}"


@router.message(Command("join"))
async def join_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    settings: Settings,
) -> None:
    code = (command.args or "").strip()
    if message.chat.type != "private":
        link = await _bot_link(message)
        await message.answer(T.JOIN_TO_GROUP.format(link=link))
        return
    if not code:
        await message.answer(T.JOIN_NOT_FOUND)
        return
    await join_by_code(message, service, code)


def _open_game_with_user(games, participant: Optional[Participant]) -> Optional[Game]:
    return games[0] if games and participant else None


@router.message(Command("wishes"))
async def wishes_handler(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    user = message.from_user
    if user is None:
        return
    games = [
        g
        for g in await service.repo.list_games_for_user(user.id)
        if g.status == STATUS_REGISTRATION
    ]
    if not games:
        await message.answer(T.WISHES_NEED_GAME)
        return
    game = games[0]
    participant = await service.repo.get_participant(game.id, user.id)
    if participant is None:
        await message.answer(T.WISHES_NEED_GAME)
        return
    await state.set_state(Wishes.wishes)
    await state.update_data(game_id=game.id, participant_id=participant.id)
    await message.answer(T.ASK_WISHES.format(limit=MAX_WISHES))


@router.message(Wishes.wishes, dialog_input)
async def wishes_input(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    raw = (message.text or "").strip()
    if raw.lower() in {"/skip", "пропустить", "-"}:
        wishes: Optional[str] = None
    elif len(raw) > MAX_WISHES:
        await message.answer(T.WISHES_TOO_LONG.format(limit=MAX_WISHES))
        return
    else:
        wishes = raw

    await state.update_data(wishes=wishes)
    await state.set_state(Wishes.about)
    await message.answer(T.ASK_ABOUT.format(limit=MAX_ABOUT))


@router.message(Wishes.about, dialog_input)
async def about_input(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    raw = (message.text or "").strip()
    if raw.lower() in {"/skip", "пропустить", "-"}:
        about: Optional[str] = None
    elif len(raw) > MAX_ABOUT:
        await message.answer(T.WISHES_TOO_LONG.format(limit=MAX_ABOUT))
        return
    else:
        about = raw

    data = await state.get_data()
    participant_id = data.get("participant_id")
    game_id = data.get("game_id")
    await state.clear()
    if not participant_id or not game_id:
        await message.answer(T.MSG_UNKNOWN)
        return
    game = await service.repo.get_game(int(game_id))
    participant = await service.repo.get_participant_by_id(int(participant_id))
    if game is None or participant is None or not game.is_registration:
        await message.answer(T.LEAVE_TOO_LATE)
        return
    await service.repo.update_profile(
        participant.id,
        wishes=data.get("wishes"),
        about=about,
        replace=True,
    )
    await message.answer(T.WISHES_SAVED)


@router.message(Command("leave"))
async def leave_handler(
    message: Message, service: GameService, settings: Settings
) -> None:
    user = message.from_user
    if user is None:
        return
    games = await service.repo.list_games_for_user(user.id)
    if not games:
        await message.answer(T.LEAVE_NO_GAME)
        return
    for game in games:
        if game.is_registration and await service.leave(game, user.id):
            await message.answer(T.LEFT_GAME.format(title=T.e(game.title)))
            return
    await message.answer(T.LEAVE_TOO_LATE)
