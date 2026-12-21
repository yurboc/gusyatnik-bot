"""Жизнь после жеребьёвки: вопросы, вручение и раскрытие.

В цикле каждый участник одновременно и дарит, и получает, поэтому команды
явно выбирают сторону пары:
    /ask  — написать тому, кому я дарю (мой получатель);
    /hint — намекнуть тому, кто дарит мне (мой даритель).
Если игр несколько, номер уточняется: /ask #3 текст, /hint #3 текст.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import Message

from const import text as T
from const.limits import MAX_ANON_PER_PAIR, MAX_ASK
from db.repositories import GameRepository
from domain.models import Game, Pair, Participant
from services.game_service import GameService
from services.roster_service import roster_lines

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


# --- состав игры ---


@router.message(Command("members"))
async def members_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
) -> None:
    """Любой участник может посмотреть полный список — без пожеланий и пар."""
    user = message.from_user
    if user is None:
        return
    games = [game for game in await repo.list_games_for_user(user.id) if game.is_active]
    if not games:
        await message.answer(T.MEMBERS_NO_GAME)
        return

    raw = (command.args or "").strip()
    game_id, _ = split_payload(raw)
    if game_id is None and raw.isdigit():
        game_id = int(raw)

    if game_id is not None:
        game = next((game for game in games if game.id == game_id), None)
        if game is None:
            await message.answer(T.GAME_NOT_IN_LIST.format(game_id=game_id))
            return
    elif len(games) == 1:
        game = games[0]
    else:
        items = "\n".join(f"{game.id}. {T.e(game.title)}" for game in games)
        await message.answer(
            T.GAMES_CHOOSE_MANY.format(items=items, example="/members #3")
        )
        return

    participants = await repo.list_participants(game.id)
    await message.answer(
        T.MEMBERS_HEADER.format(
            title=T.e(game.title),
            count=len(participants),
            list=roster_lines(participants),
        )
    )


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
    # Получатель должен отвечать той командой, которая ведёт обратно к отправителю:
    # если писал даритель — отвечаем через /hint, если получатель — через /ask.
    reply_cmd = "/hint" if as_giver else "/ask"
    who = T.ANON_WHO_GIVER if as_giver else T.ANON_WHO_RECEIVER
    game_label = f"{T.e(context.game.title)} · #{context.game.id}"
    try:
        await message.bot.send_message(
            target.user_id,
            T.ANON_INCOMING.format(
                text=T.e(text),
                who=who,
                game=game_label,
                reply_cmd=f"{reply_cmd} #{context.game.id}",
            ),
        )
    except Exception:  # noqa: BLE001
        logger.warning("Анонимное сообщение не доставлено %s", target.user_id)
        await message.answer(T.ASK_UNDELIVERED)
        return
    await message.answer(T.ASK_SENT_TO_RECEIVER if as_giver else T.HINT_SENT_TO_GIVER)
