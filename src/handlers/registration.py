"""Регистрация в игре, пожелания, выход."""

from __future__ import annotations

import logging
from typing import Optional, Sequence

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import Message

from config import Settings
from const import text as T
from const.limits import MAX_ABOUT, MAX_WISHES, STATUS_REGISTRATION
from const.states import Wishes
from domain.models import Game
from services.game_service import GameService, JoinStatus
from services.roster_service import RosterService

logger = logging.getLogger(__name__)
router = Router(name=__name__)


def dialog_input(message: Message) -> bool:
    """Пропускает обычный текст и /skip, но не чужие команды."""
    text = (message.text or "").strip()
    if not text.startswith("/"):
        return True
    return text.split()[0].lower() == "/skip"


def game_choice_keyboard(games: Sequence[Game], action: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"{game.id} · {game.title}"[:60],
                callback_data=f"pick{action}:{game.id}",
            )
        ]
        for game in games
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def games_list_text(games: Sequence[Game]) -> str:
    return "\n".join(f"{game.id}. {T.e(game.title)}" for game in games)


async def join_by_code(
    message: Message,
    service: GameService,
    roster: RosterService,
    code: str,
) -> None:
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
        await message.answer(T.JOIN_FULL)
        return
    if result.status is JoinStatus.ALREADY:
        await message.answer(T.JOIN_ALREADY.format(title=T.e(game.title)))
        return

    await message.answer(T.JOIN_OK.format(title=T.e(game.title), count=result.count))
    await roster.announce(
        game.id,
        T.ROSTER_JOINED.format(name=user.full_name),
        skip_user_id=user.id,
    )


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
    roster: RosterService,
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
    await join_by_code(message, service, roster, code)


async def begin_wishes(
    message: Message,
    state: FSMContext,
    service: GameService,
    game: Game,
    user_id: Optional[int] = None,
) -> None:
    if user_id is None:
        user = message.from_user
        user_id = user.id if user else None
    if user_id is None:
        return
    if message.chat.type != "private":
        await message.answer(T.WORK_ONLY_PRIVATE)
        return
    participant = await service.repo.get_participant(game.id, user_id)
    if participant is None or not game.is_registration:
        await message.answer(T.WISHES_NEED_GAME)
        return
    await state.set_state(Wishes.wishes)
    await state.update_data(game_id=game.id, participant_id=participant.id)
    await message.answer(T.ASK_WISHES.format(limit=MAX_WISHES))


@router.message(Command("wishes"))
async def wishes_handler(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    user = message.from_user
    if user is None:
        return
    if message.chat.type != "private":
        await message.answer(T.WORK_ONLY_PRIVATE)
        return
    games = [
        game
        for game in await service.repo.list_games_for_user(user.id)
        if game.status == STATUS_REGISTRATION
        and await service.repo.get_participant(game.id, user.id) is not None
    ]
    if not games:
        await message.answer(T.WISHES_NEED_GAME)
        return

    raw = (command.args or "").strip().lstrip("#")
    if raw.isdigit():
        chosen = next((game for game in games if game.id == int(raw)), None)
        if chosen is None:
            await message.answer(T.GAME_NOT_IN_LIST.format(game_id=raw))
            return
        await begin_wishes(message, state, service, chosen)
        return

    if len(games) == 1:
        await begin_wishes(message, state, service, games[0])
        return

    await message.answer(
        T.GAMES_CHOOSE, reply_markup=game_choice_keyboard(games, "wishes")
    )


@router.callback_query(lambda query: (query.data or "").startswith("pickwishes:"))
async def pick_wishes(
    query: CallbackQuery,
    state: FSMContext,
    service: GameService,
) -> None:
    await query.answer()
    game_id = int((query.data or "").split(":")[1])
    game = await service.repo.get_game(game_id)
    if game is None or not game.is_registration:
        await query.message.answer(T.JOIN_CLOSED.format(title=T.e("игра")))
        return
    await begin_wishes(query.message, state, service, game, user_id=query.from_user.id)


@router.message(Wishes.wishes, dialog_input)
async def wishes_input(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    if message.text is None:
        await message.answer(T.TEXT_ONLY)
        return
    raw = message.text.strip()
    if raw == "-":
        wishes: Optional[str] = None
    elif raw.lower() in {"/skip", "пропустить"}:
        data = await state.get_data()
        pid = data.get("participant_id")
        existing = await service.repo.get_participant_by_id(int(pid)) if pid else None
        wishes = existing.wishes if existing else None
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
    if message.text is None:
        await message.answer(T.TEXT_ONLY)
        return
    raw = message.text.strip()
    if raw == "-":
        about: Optional[str] = None
    elif raw.lower() in {"/skip", "пропустить"}:
        data = await state.get_data()
        pid = data.get("participant_id")
        existing = await service.repo.get_participant_by_id(int(pid)) if pid else None
        about = existing.about if existing else None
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
    message: Message,
    command: CommandObject,
    service: GameService,
    roster: RosterService,
    settings: Settings,
) -> None:
    user = message.from_user
    if user is None:
        return
    joined = await service.repo.list_games_for_user(user.id)
    games = [game for game in joined if game.is_registration]
    if not games:
        await message.answer(T.LEAVE_TOO_LATE if joined else T.LEAVE_NO_GAME)
        return
    raw = (command.args or "").strip().lstrip("#")
    if raw.isdigit():
        chosen = next((game for game in games if game.id == int(raw)), None)
        if chosen is None:
            await message.answer(T.GAME_NOT_IN_LIST.format(game_id=raw))
            return
        games_to_check = [chosen]
    elif len(games) == 1:
        games_to_check = games
    else:
        items = "\n".join(f"{game.id}. {T.e(game.title)}" for game in games)
        await message.answer(T.LEAVE_CHOOSE.format(items=items))
        return
    for game in games_to_check:
        if await service.leave(game, user.id):
            await message.answer(T.LEFT_GAME.format(title=T.e(game.title)))
            await roster.announce(
                game.id,
                T.ROSTER_LEFT.format(name=user.full_name),
                skip_user_id=user.id,
            )
            return
    await message.answer(T.LEAVE_TOO_LATE)
