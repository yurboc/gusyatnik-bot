"""Жизнь после жеребьёвки: вопросы, вручение, раскрытие, благодарности.

В цикле каждый участник одновременно и дарит, и получает, поэтому команды
явно выбирают сторону пары:
    /ask  — написать тому, кому я дарю (мой получатель);
    /hint — намекнуть тому, кто дарит мне (мой даритель).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from const import text as T
from const.limits import MAX_ANON_PER_PAIR, MAX_ASK, MAX_THANKS
from db.repositories import GameRepository
from domain.models import Game, Pair, Participant
from keyboards.inline import reveal_keyboard
from services.delivery_service import DeliveryService
from services.game_service import GameService

logger = logging.getLogger(__name__)
router = Router(name=__name__)


@dataclass
class PairContext:
    game: Game
    participant: Participant
    pair: Pair


async def _collect(
    repo: GameRepository,
    user_id: int,
    game_id: Optional[int],
    as_giver: bool,
) -> Optional[PairContext]:
    games = await repo.list_games_for_user(user_id)
    if game_id is not None:
        games = [g for g in games if g.id == game_id]
    for game in games:
        if not game.is_drawn:
            continue
        participant = await repo.get_participant(game.id, user_id)
        if participant is None:
            continue
        if as_giver:
            pair = await repo.pair_by_giver(game.id, participant.id)
        else:
            pair = await repo.pair_by_receiver(game.id, participant.id)
        if pair is not None:
            return PairContext(game, participant, pair)
    return None


async def pair_as_giver(
    repo: GameRepository, user_id: int, game_id: Optional[int] = None
) -> Optional[PairContext]:
    return await _collect(repo, user_id, game_id, as_giver=True)


async def pair_as_receiver(
    repo: GameRepository, user_id: int, game_id: Optional[int] = None
) -> Optional[PairContext]:
    return await _collect(repo, user_id, game_id, as_giver=False)


async def mark_received(
    repo: GameRepository, delivery: DeliveryService, ctx: PairContext
) -> str:
    if ctx.participant.received_at is not None:
        return T.RECEIVED_ALREADY
    await repo.set_received(ctx.participant.id)
    giver = await repo.get_participant_by_id(ctx.pair.giver_id)
    if giver is not None:
        await delivery.notify(
            giver.user_id,
            T.GIFT_DELIVERED_NOTICE.format(name=T.e(ctx.participant.display_name)),
            reply_markup=reveal_keyboard(ctx.game.id),
        )
    return T.RECEIVED_OK


async def reveal_giver(repo: GameRepository, bot: Bot, ctx: PairContext) -> str:
    if ctx.participant.revealed_at is not None:
        return T.REVEAL_ALREADY
    await repo.set_revealed(ctx.participant.id)
    receiver = await repo.get_participant_by_id(ctx.pair.receiver_id)
    if receiver is not None:
        username = f"@{receiver.username}" if receiver.username else ""
        try:
            await bot.send_message(
                receiver.user_id,
                T.REVEAL_NOTICE.format(
                    name=T.e(ctx.participant.display_name), username=username
                ),
            )
        except Exception:  # noqa: BLE001 - получатель мог заблокировать бота
            logger.warning("Не смог отправить раскрытие %s", receiver.user_id)
    return T.REVEAL_OK


@router.message(Command("received"))
async def received_handler(
    message: Message,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
) -> None:
    user = message.from_user
    if user is None:
        return
    ctx = await pair_as_receiver(repo, user.id)
    if ctx is None:
        await message.answer(T.RECEIVED_NO_PAIR)
        return
    await message.answer(await mark_received(repo, delivery, ctx))


@router.callback_query(lambda query: (query.data or "").startswith("received:"))
async def received_callback(
    query: CallbackQuery,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
) -> None:
    await query.answer()
    game_id = int((query.data or "").split(":")[1])
    ctx = await pair_as_receiver(repo, query.from_user.id, game_id)
    if ctx is None:
        await query.message.answer(T.RECEIVED_NO_PAIR)
        return
    await query.message.answer(await mark_received(repo, delivery, ctx))


@router.message(Command("reveal"))
async def reveal_handler(
    message: Message, service: GameService, repo: GameRepository
) -> None:
    user = message.from_user
    if user is None:
        return
    ctx = await pair_as_giver(repo, user.id)
    if ctx is None:
        await message.answer(T.REVEAL_NO_PAIR)
        return
    await message.answer(await reveal_giver(repo, message.bot, ctx))


@router.callback_query(lambda query: (query.data or "").startswith("reveal:"))
async def reveal_callback(
    query: CallbackQuery, service: GameService, repo: GameRepository
) -> None:
    await query.answer()
    game_id = int((query.data or "").split(":")[1])
    ctx = await pair_as_giver(repo, query.from_user.id, game_id)
    if ctx is None:
        await query.message.answer(T.REVEAL_NO_PAIR)
        return
    await query.message.answer(await reveal_giver(repo, query.bot, ctx))


@router.message(Command("ask"))
async def ask_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
) -> None:
    await _anon_command(message, command, repo, as_giver=True)


@router.message(Command("hint"))
async def hint_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
) -> None:
    await _anon_command(message, command, repo, as_giver=False)


async def _anon_command(
    message: Message, command: CommandObject, repo: GameRepository, as_giver: bool
) -> None:
    user = message.from_user
    if user is None:
        return
    text = (command.args or "").strip()
    if not text:
        await message.answer(T.ASK_USAGE)
        return
    if len(text) > MAX_ASK:
        await message.answer(T.ASK_TOO_LONG.format(limit=MAX_ASK))
        return

    ctx = (
        await pair_as_giver(repo, user.id)
        if as_giver
        else await pair_as_receiver(repo, user.id)
    )
    if ctx is None:
        await message.answer(T.ASK_NO_RECEIVER if as_giver else T.HINT_NO_GIVER)
        return

    target_id = ctx.pair.receiver_id if as_giver else ctx.pair.giver_id
    target = await repo.get_participant_by_id(target_id)
    if target is None:
        await message.answer(T.ASK_NO_RECEIVER if as_giver else T.HINT_NO_GIVER)
        return

    count = await repo.count_messages(ctx.game.id, ctx.participant.id, target.id)
    if count >= MAX_ANON_PER_PAIR:
        await message.answer(T.ASK_TOO_MANY)
        return

    await repo.add_message(ctx.game.id, ctx.participant.id, target.id, text)
    try:
        await message.bot.send_message(
            target.user_id, T.ANON_INCOMING.format(text=T.e(text))
        )
    except Exception:  # noqa: BLE001
        logger.warning("Анонимное сообщение не доставлено %s", target.user_id)
        await message.answer(T.ASK_UNDELIVERED)
        return
    await message.answer(T.ASK_SENT_TO_RECEIVER if as_giver else T.HINT_SENT_TO_GIVER)


@router.message(Command("thanks"))
async def thanks_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
) -> None:
    user = message.from_user
    if user is None:
        return
    body = (command.args or "").strip()
    if not body:
        await message.answer(T.ASK_USAGE)
        return
    if len(body) > MAX_THANKS:
        await message.answer(T.THANKS_TOO_LONG.format(limit=MAX_THANKS))
        return

    ctx = await pair_as_receiver(repo, user.id)
    if ctx is None:
        await message.answer(T.THANKS_NO_PAIR)
        return
    giver = await repo.get_participant_by_id(ctx.pair.giver_id)
    if giver is not None and giver.revealed_at is not None:
        payload = T.THANKS_PUBLIC.format(text=T.e(body), name=T.e(giver.display_name))
    else:
        payload = T.THANKS_PUBLIC_ANON.format(text=T.e(body))
    try:
        await message.bot.send_message(ctx.game.chat_id, payload)
    except Exception:  # noqa: BLE001
        logger.warning("Не смог опубликовать благодарность в чат %s", ctx.game.chat_id)
        await message.answer(T.THANKS_FAILED)
        return
    await message.answer(T.THANKS_SENT)
