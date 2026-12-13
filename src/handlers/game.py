"""Жизнь после жеребьёвки: вопросы, вручение, раскрытие, благодарности.

В цикле каждый участник одновременно и дарит, и получает, поэтому команды
явно выбирают сторону пары:
    /ask  — написать тому, кому я дарю (мой получатель);
    /hint — намекнуть тому, кто дарит мне (мой даритель).
Если игр несколько, номер уточняется: /ask #3 текст, /received 3.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import Message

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


def split_payload(args: str) -> Tuple[Optional[int], str]:
    """'#3 текст' → (3, 'текст'); '#3' → (3, ''); 'просто текст' → (None, ...)."""
    text = (args or "").strip()
    if text.startswith("#"):
        head, _, rest = text[1:].partition(" ")
        if head.isdigit():
            return int(head), rest.strip()
    return None, text


async def all_contexts(
    repo: GameRepository, user_id: int, as_giver: bool
) -> List[PairContext]:
    contexts: List[PairContext] = []
    for game in await repo.list_games_for_user(user_id):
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
            contexts.append(PairContext(game, participant, pair))
    return contexts


def _select(
    contexts: Sequence[PairContext], game_id: Optional[int]
) -> Tuple[Optional[PairContext], Sequence[PairContext]]:
    """Возвращает выбранный контекст либо список для уточнения."""
    if game_id is not None:
        for context in contexts:
            if context.game.id == game_id:
                return context, ()
        return None, ()
    if len(contexts) == 1:
        return contexts[0], ()
    return None, contexts


def choose_keyboard(
    contexts: Sequence[PairContext], action: str
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"{ctx.game.id} · {ctx.game.title}"[:60],
                callback_data=f"pick{action}:{ctx.game.id}",
            )
        ]
        for ctx in contexts
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def games_list(contexts: Sequence[PairContext]) -> str:
    return "\n".join(f"{ctx.game.id}. {T.e(ctx.game.title)}" for ctx in contexts)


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


# --- вручение ---


@router.message(Command("received"))
async def received_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
) -> None:
    user = message.from_user
    if user is None:
        return
    raw = (command.args or "").strip()
    game_id, _ = split_payload(raw)
    if game_id is None and raw.isdigit():
        game_id = int(raw)
    contexts = await all_contexts(repo, user.id, as_giver=False)
    if not contexts:
        await message.answer(T.RECEIVED_NO_PAIR)
        return
    context, choices = _select(contexts, game_id)
    if context is None and game_id is not None:
        await message.answer(T.GAME_NOT_IN_LIST.format(game_id=game_id))
        return
    if context is None:
        await message.answer(
            T.GAMES_CHOOSE, reply_markup=choose_keyboard(choices, "received")
        )
        return
    await message.answer(await mark_received(repo, delivery, context))


@router.callback_query(lambda query: (query.data or "").startswith("received:"))
async def received_callback(
    query: CallbackQuery,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
) -> None:
    await query.answer()
    await _received_by_game(query, repo, delivery)


@router.callback_query(lambda query: (query.data or "").startswith("pickreceived:"))
async def pick_received_callback(
    query: CallbackQuery,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
) -> None:
    await query.answer()
    await _received_by_game(query, repo, delivery)


async def _received_by_game(
    query: CallbackQuery, repo: GameRepository, delivery: DeliveryService
) -> None:
    game_id = int((query.data or "").split(":")[1])
    contexts = await all_contexts(repo, query.from_user.id, as_giver=False)
    context, _ = _select(contexts, game_id)
    if context is None:
        await query.message.answer(T.RECEIVED_NO_PAIR)
        return
    await query.message.answer(await mark_received(repo, delivery, context))


# --- раскрытие ---


@router.message(Command("reveal"))
async def reveal_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
) -> None:
    user = message.from_user
    if user is None:
        return
    raw = (command.args or "").strip()
    game_id, _ = split_payload(raw)
    if game_id is None and raw.isdigit():
        game_id = int(raw)
    contexts = await all_contexts(repo, user.id, as_giver=True)
    if not contexts:
        await message.answer(T.REVEAL_NO_PAIR)
        return
    context, choices = _select(contexts, game_id)
    if context is None and game_id is not None:
        await message.answer(T.GAME_NOT_IN_LIST.format(game_id=game_id))
        return
    if context is None:
        await message.answer(
            T.GAMES_CHOOSE, reply_markup=choose_keyboard(choices, "reveal")
        )
        return
    await message.answer(await reveal_giver(repo, message.bot, context))


@router.callback_query(lambda query: (query.data or "").startswith("reveal:"))
async def reveal_callback(
    query: CallbackQuery, service: GameService, repo: GameRepository
) -> None:
    await query.answer()
    await _reveal_by_game(query, repo)


@router.callback_query(lambda query: (query.data or "").startswith("pickreveal:"))
async def pick_reveal_callback(
    query: CallbackQuery, service: GameService, repo: GameRepository
) -> None:
    await query.answer()
    await _reveal_by_game(query, repo)


async def _reveal_by_game(query: CallbackQuery, repo: GameRepository) -> None:
    game_id = int((query.data or "").split(":")[1])
    contexts = await all_contexts(repo, query.from_user.id, as_giver=True)
    context, _ = _select(contexts, game_id)
    if context is None:
        await query.message.answer(T.REVEAL_NO_PAIR)
        return
    await query.message.answer(await reveal_giver(repo, query.bot, context))


# --- анонимные сообщения ---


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
    game_id, text = split_payload(command.args or "")
    if not text:
        await message.answer(T.ASK_USAGE)
        return
    if len(text) > MAX_ASK:
        await message.answer(T.ASK_TOO_LONG.format(limit=MAX_ASK))
        return

    contexts = await all_contexts(repo, user.id, as_giver=as_giver)
    empty_key = T.ASK_NO_RECEIVER if as_giver else T.HINT_NO_GIVER
    if not contexts:
        await message.answer(empty_key)
        return
    context, choices = _select(contexts, game_id)
    if context is None and game_id is not None:
        await message.answer(T.GAME_NOT_IN_LIST.format(game_id=game_id))
        return
    if context is None:
        example = "/ask #3 текст" if as_giver else "/hint #3 текст"
        await message.answer(
            T.GAMES_CHOOSE_MANY.format(items=games_list(choices), example=example)
        )
        return

    target_id = context.pair.receiver_id if as_giver else context.pair.giver_id
    target = await repo.get_participant_by_id(target_id)
    if target is None:
        await message.answer(empty_key)
        return

    count = await repo.count_messages(
        context.game.id, context.participant.id, target.id
    )
    if count >= MAX_ANON_PER_PAIR:
        await message.answer(T.ASK_TOO_MANY)
        return

    await repo.add_message(context.game.id, context.participant.id, target.id, text)
    try:
        await message.bot.send_message(
            target.user_id, T.ANON_INCOMING.format(text=T.e(text))
        )
    except Exception:  # noqa: BLE001
        logger.warning("Анонимное сообщение не доставлено %s", target.user_id)
        await message.answer(T.ASK_UNDELIVERED)
        return
    await message.answer(T.ASK_SENT_TO_RECEIVER if as_giver else T.HINT_SENT_TO_GIVER)


# --- благодарность ---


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
    game_id, body = split_payload(command.args or "")
    if not body:
        await message.answer(T.ASK_USAGE)
        return
    if len(body) > MAX_THANKS:
        await message.answer(T.THANKS_TOO_LONG.format(limit=MAX_THANKS))
        return

    contexts = await all_contexts(repo, user.id, as_giver=False)
    if not contexts:
        await message.answer(T.THANKS_NO_PAIR)
        return
    context, choices = _select(contexts, game_id)
    if context is None and game_id is not None:
        await message.answer(T.GAME_NOT_IN_LIST.format(game_id=game_id))
        return
    if context is None:
        await message.answer(
            T.GAMES_CHOOSE_MANY.format(
                items=games_list(choices), example="/thanks #3 текст"
            )
        )
        return

    giver = await repo.get_participant_by_id(context.pair.giver_id)
    if giver is not None and giver.revealed_at is not None:
        payload = T.THANKS_PUBLIC.format(text=T.e(body), name=T.e(giver.display_name))
    else:
        payload = T.THANKS_PUBLIC_ANON.format(text=T.e(body))
    if not context.game.has_chat:
        # Игра создана в личке: публикацию делает организатор.
        try:
            await message.bot.send_message(
                context.game.created_by,
                T.THANKS_TO_ADMIN.format(
                    title=T.e(context.game.title),
                    text=T.e(body),
                    name=T.e(context.participant.display_name),
                ),
            )
        except Exception:  # noqa: BLE001
            logger.warning(
                "Не смог переслать благодарность организатору %s",
                context.game.created_by,
            )
            await message.answer(T.THANKS_FAILED)
            return
        await message.answer(T.THANKS_FORWARDED)
        return

    try:
        await message.bot.send_message(context.game.chat_id, payload)
    except Exception:  # noqa: BLE001
        logger.warning(
            "Не смог опубликовать благодарность в чат %s", context.game.chat_id
        )
        await message.answer(T.THANKS_FAILED)
        return
    await message.answer(T.THANKS_SENT)
