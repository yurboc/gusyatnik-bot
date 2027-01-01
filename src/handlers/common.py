"""Старт, справка, статус, отмена диалога."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import Settings
from const import text as T
from db.repositories import GameRepository
from domain.models import format_datetime, status_label
from handlers.helpers import answer_long
from handlers.registration import join_by_code
from services.game_service import GameService
from services.roster_service import RosterService
from version import __version__

logger = logging.getLogger(__name__)
router = Router(name=__name__)


@router.message(CommandStart())
async def start_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    roster: RosterService,
    settings: Settings,
) -> None:
    payload = (command.args or "").strip()
    if payload.startswith("join_"):
        await join_by_code(message, service, roster, payload[len("join_") :])
        return
    if message.chat.type != "private":
        await message.answer(T.MSG_START_GROUP)
        return
    await message.answer(T.MSG_START)


@router.message(Command("help"))
async def help_handler(
    message: Message,
    service: GameService,
    settings: Settings,
) -> None:
    user_id = message.from_user.id if message.from_user else 0
    body = T.MSG_HELP_PARTICIPANT
    if message.chat.type != "private":
        # В общем чате списка организаторских команд нет: их видно всем,
        # а нажать и выполнить может только организатор.
        body += T.MSG_HELP_GROUP
        await message.answer(body)
        return
    if user_id in settings.admin_ids:
        body += T.MSG_HELP_ADMIN + T.MSG_HELP_GLOBAL
    else:
        own = await service.repo.last_game_of_admin(user_id)
        if own is not None:
            body += T.MSG_HELP_ADMIN
    await message.answer(body)


@router.message(Command("version"))
async def version_handler(message: Message) -> None:
    await message.answer(T.VERSION_INFO.format(version=__version__))


@router.message(Command("cancel"))
async def cancel_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(T.MSG_CANCELLED)


@router.message(Command("status"))
async def status_handler(
    message: Message,
    service: GameService,
    settings: Settings,
    repo: GameRepository,
) -> None:
    user_id = message.from_user.id if message.from_user else 0
    games = await service.repo.list_games_for_user(user_id)
    if not games:
        await message.answer(T.STATUS_NO_GAMES)
        return

    blocks = []
    for game in games:
        participant = await repo.get_participant(game.id, user_id)
        count = await repo.count_participants(game.id)
        task = ""
        if game.is_drawn and participant is not None:
            pair = await repo.pair_by_giver(game.id, participant.id)
            if pair is not None:
                task = T.STATUS_TASK_SENT
        deadline = ""
        if game.reg_deadline:
            deadline = ", регистрация до " + format_datetime(
                game.reg_deadline, settings.timezone
            )
        blocks.append(
            T.STATUS_ITEM.format(
                title=T.e(game.title),
                status=status_label(game.status),
                participants=count,
                deadline=deadline,
                task=task,
            )
        )
    await answer_long(message, "\n\n".join(blocks))
