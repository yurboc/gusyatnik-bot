"""Команды организатора: создание игры, жеребьёвка, пары, итоги."""

from __future__ import annotations

import logging
from typing import Optional

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Settings
from const import text as T
from const.limits import (
    MAX_BUDGET,
    MAX_PARTICIPANTS,
    MAX_TITLE,
    STATUS_CANCELLED,
    STATUS_DRAWN,
    STATUS_FINISHED,
    STATUS_REGISTRATION,
)
from const.states import NewGame
from db.repositories import GameRepository
from domain.draw import (
    DrawAlreadyDone,
    DrawError,
    NotEnoughParticipants,
    UnsolvableDraw,
)
from domain.models import is_past_date, parse_user_datetime, utcnow
from handlers.helpers import (
    answer_long,
    game_details,
    is_admin,
    parse_game_only,
    prompt,
    resolve_game,
    split_game_arg,
)
from handlers.registration import dialog_input
from keyboards.inline import confirm_keyboard, invite_keyboard
from services.delivery_service import DeliveryService
from domain.pairs import pairs_lines
from services.game_service import GameService
from services.roster_service import RosterService
from version import __version__

logger = logging.getLogger(__name__)
router = Router(name=__name__)


async def _admin_game(
    message: Message,
    repo: GameRepository,
    settings: Settings,
    command: CommandObject,
    allow_inactive: bool = False,
    takes_data: bool = False,
) -> Optional[tuple]:
    """Возвращает (игра, данные команды) или None, уже ответив в чат.

    Команды с данными (`takes_data`) принимают номер только как `#N`,
    остальные — и `N`, и `#N`; лишние аргументы не игнорируются.
    """
    user = message.from_user
    if takes_data:
        game_id, payload = split_game_arg(command.args or "")
    else:
        game_id, valid = parse_game_only(command.args or "")
        payload = ""
        if not valid:
            await message.answer(T.NO_ARGS_USAGE.format(command=command.command))
            return None
    if user is not None and game_id is None and message.chat.type == "private":
        games = await repo.active_games_of_admin(user.id)
        if len(games) > 1:
            items = "\n".join(f"{game.id}. {T.e(game.title)}" for game in games)
            await message.answer(T.CHOOSE_GAME_ADMIN.format(items=items))
            return None
    game = await resolve_game(
        message, repo, settings, game_id, allow_inactive=allow_inactive
    )
    if game is None:
        await message.answer(T.NO_ACTIVE_GAME)
        return None
    user_id = message.from_user.id if message.from_user else 0
    if not is_admin(game, user_id, settings):
        await message.answer(T.ADMIN_ONLY)
        return None
    return game, payload


def date_error(raw: str, tz) -> str:
    return T.PAST_DATE if is_past_date(raw, tz) else T.BAD_DATETIME


def game_line(game) -> str:
    return T.GAME_LINE.format(title=T.e(game.title), game_id=game.id)


# --- создание игры ---


@router.message(Command("newgame"))
async def newgame_handler(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    chat_id = 0
    if message.chat.type != "private":
        existing = await service.repo.active_game_in_chat(message.chat.id)
        if existing is not None:
            template = (
                T.NEWGAME_EXISTS_GROUP
                if message.chat.type != "private"
                else T.NEWGAME_EXISTS
            )
            await message.answer(template.format(title=T.e(existing.title)))
            return
        chat_id = message.chat.id
    await state.set_state(NewGame.title)
    await state.update_data(chat_id=chat_id)
    await prompt(message, T.ASK_TITLE)


@router.message(NewGame.title, dialog_input)
async def newgame_title(message: Message, state: FSMContext) -> None:
    if message.text is None:
        await prompt(message, T.TEXT_ONLY)
        return
    title = (message.text or "").strip()
    if title.lower().startswith("/skip"):
        title = "Гусятник"
    if not title or len(title) > MAX_TITLE:
        await prompt(message, T.BAD_TITLE)
        return
    await state.update_data(title=title)
    await state.set_state(NewGame.budget)
    await prompt(message, T.ASK_BUDGET)


@router.message(NewGame.budget, dialog_input)
async def newgame_budget(message: Message, state: FSMContext) -> None:
    if message.text is None:
        await prompt(message, T.TEXT_ONLY)
        return
    raw = (message.text or "").strip()
    budget = None
    if raw.lower().startswith("/skip") or raw in {"-", "—", "нет"}:
        budget = None
    else:
        budget = raw.replace("₽", "").replace("руб", "").strip() or None
        if budget and len(budget) > MAX_BUDGET:
            await prompt(message, T.BAD_BUDGET.format(limit=MAX_BUDGET))
            return
    await state.update_data(budget=budget)
    await state.set_state(NewGame.event_at)
    await prompt(message, T.ASK_EVENT_AT)


@router.message(NewGame.event_at, dialog_input)
async def newgame_event_at(
    message: Message, state: FSMContext, settings: Settings
) -> None:
    if message.text is None:
        await prompt(message, T.TEXT_ONLY)
        return
    raw = (message.text or "").strip()
    event_at = None
    if not raw.lower().startswith("/skip") and raw not in {"-", "—", "нет"}:
        event_at = parse_user_datetime(raw, settings.timezone)
        if event_at is None:
            await prompt(message, date_error(raw, settings.timezone))
            return
    await state.update_data(event_at=event_at.isoformat() if event_at else None)
    await state.set_state(NewGame.reg_deadline)
    await prompt(
        message,
        (
            T.ASK_REG_DEADLINE_GROUP
            if message.chat.type != "private"
            else T.ASK_REG_DEADLINE
        ),
    )


@router.message(NewGame.reg_deadline, dialog_input)
async def newgame_reg_deadline(
    message: Message,
    state: FSMContext,
    service: GameService,
    settings: Settings,
) -> None:
    if message.text is None:
        await prompt(message, T.TEXT_ONLY)
        return
    raw = (message.text or "").strip()
    reg_deadline = None
    if not raw.lower().startswith("/skip") and raw not in {"-", "—", "нет"}:
        reg_deadline = parse_user_datetime(raw, settings.timezone, end_of_day=True)
        if reg_deadline is None:
            await prompt(message, date_error(raw, settings.timezone))
            return

    data = await state.get_data()
    event_raw = data.get("event_at")
    if event_raw and reg_deadline is not None:
        from datetime import datetime as _dt

        if reg_deadline > _dt.fromisoformat(event_raw):
            await prompt(message, T.BAD_DEADLINE_ORDER)
            return
    await state.clear()
    event_at = data.get("event_at")
    event_dt = None
    if event_at:
        from datetime import datetime

        event_dt = datetime.fromisoformat(event_at)

    user = message.from_user
    if user is None:
        return
    stored_chat_id = data.get("chat_id")
    if stored_chat_id and int(stored_chat_id) != 0:
        existing = await service.repo.active_game_in_chat(int(stored_chat_id))
        if existing is not None:
            await message.answer(
                T.NEWGAME_EXISTS_GROUP.format(title=T.e(existing.title))
            )
            return
    game = await service.create_game(
        chat_id=int(stored_chat_id if stored_chat_id is not None else 0),
        title=str(data.get("title") or "Гусятник"),
        created_by=user.id,
        budget=data.get("budget"),
        event_at=event_dt,
        reg_deadline=reg_deadline,
    )
    me = await message.bot.me()
    link = f"https://t.me/{me.username}?start=join_{game.invite_code}"
    details = game_details(game, settings.timezone)
    if game.has_chat:
        sent = await message.bot.send_message(
            game.chat_id,
            T.INVITE_TEXT.format(title=T.e(game.title), details=details),
            reply_markup=invite_keyboard(link),
        )
        await service.repo.set_invite_message(game.id, sent.message_id)
    else:
        # Два сообщения: первое — чистая карточка для пересылки в чат клуба,
        # второе — инструкция организатору (её пересылать не нужно).
        await message.answer(
            T.INVITE_FORWARD.format(title=T.e(game.title), details=details, link=link)
        )
        await message.answer(
            T.ORGANIZER_DM_HELP.format(title=T.e(game.title), game_id=game.id)
        )
    logger.info("Создана игра %s, чат %s", game.id, game.chat_id)


# --- жеребьёвка ---


@router.message(Command("draw"))
async def draw_handler(
    message: Message,
    command: CommandObject,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command)
    if resolved is None:
        return
    game, _ = resolved
    if not game.is_registration:
        await message.answer(T.DRAW_NOT_REGISTRATION)
        return
    try:
        result = await service.draw(game.id)
    except NotEnoughParticipants as exc:
        await message.answer(T.DRAW_NOT_ENOUGH.format(min=exc.minimum, count=exc.count))
        return
    except UnsolvableDraw:
        names = await service.unsolvable_report(game.id)
        await message.answer(
            T.DRAW_UNSOLVABLE.format(
                names=", ".join(T.e(name) for name in names) or "некоторых участников"
            )
        )
        return
    except DrawAlreadyDone:
        await message.answer(T.DRAW_NOT_REGISTRATION)
        return
    except DrawError as exc:
        await message.answer(T.DRAW_FAILED.format(error=T.e(str(exc))))
        return

    report = await delivery.send_tasks(game, result.pairs)
    if report.failed:
        await repo.record_event("delivery_failed", game.id, len(report.failed))
    body = (T.DRAW_OK_GROUP if message.chat.type != "private" else T.DRAW_OK).format(
        count=len(result.pairs)
    )
    if report.failed:
        template = (
            T.DRAW_DELIVERY_REPORT_GROUP
            if message.chat.type != "private"
            else T.DRAW_DELIVERY_REPORT
        )
        body += template.format(
            count=len(report.failed), names=T.e(report.failed_names)
        )
    await message.answer(body)


@router.message(Command("resetdraw"))
async def resetdraw_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command)
    if resolved is None:
        return
    game, payload = resolved
    if not game.is_drawn:
        await message.answer(T.PAIRS_NOT_DRAWN)
        return
    await message.answer(
        T.DRAW_CONFIRM_RESET + game_line(game),
        reply_markup=confirm_keyboard("reset", game.id),
    )


# --- запреты ---


@router.message(Command("exclude"))
async def exclude_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, takes_data=True)
    if resolved is None:
        return
    game, payload = resolved
    parts = payload.split()
    if len(parts) != 2:
        await message.answer(T.EXCLUDE_NEED_TWO)
        return
    a = await repo.find_participant(game.id, parts[0])
    b = await repo.find_participant(game.id, parts[1])
    if a is None:
        await message.answer(T.EXCLUDE_NOT_FOUND.format(who=T.e(parts[0])))
        return
    if b is None:
        await message.answer(T.EXCLUDE_NOT_FOUND.format(who=T.e(parts[1])))
        return
    if a.id == b.id:
        await message.answer(T.EXCLUDE_SELF)
        return
    added = await repo.add_exclusion(game.id, a.id, b.id)
    if not added:
        await message.answer(T.EXCLUDE_EXISTS)
        return
    await message.answer(
        T.EXCLUDE_OK.format(
            a=T.e(a.display_name),
            b=T.e(b.display_name),
        )
    )


@router.message(Command("unexclude"))
async def unexclude_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, takes_data=True)
    if resolved is None:
        return
    game, payload = resolved
    parts = payload.split()
    if len(parts) != 2:
        await message.answer(T.EXCLUDE_NEED_TWO)
        return
    a = await repo.find_participant(game.id, parts[0])
    b = await repo.find_participant(game.id, parts[1])
    if a is None or b is None:
        await message.answer(T.EXCLUDE_NOT_FOUND.format(who=T.e(parts[-1])))
        return
    removed = await repo.remove_exclusion(game.id, a.id, b.id)
    if not removed:
        await message.answer(T.UNEXCLUDE_NOT_FOUND)
        return
    await message.answer(
        T.UNEXCLUDE_OK.format(a=T.e(a.display_name), b=T.e(b.display_name))
    )


@router.message(Command("exclusions"))
async def exclusions_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command)
    if resolved is None:
        return
    game, payload = resolved
    rows = await repo.list_exclusions(game.id)
    if not rows:
        await message.answer(T.EXCLUSIONS_EMPTY)
        return
    participants = {p.id: p for p in await repo.list_participants(game.id)}
    items = []
    for a_id, b_id in rows:
        a = participants.get(a_id)
        b = participants.get(b_id)
        if a and b:
            items.append(f"• {T.e(a.display_name)} ↔ {T.e(b.display_name)}")
    await answer_long(
        message,
        T.EXCLUSIONS_LIST.format(title=T.e(game.title), items="\n".join(items) or "—"),
    )


# --- выдача админу ---


@router.message(Command("pairs"))
async def pairs_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, allow_inactive=True)
    if resolved is None:
        return
    game, payload = resolved
    if not game.is_drawn:
        await message.answer(T.PAIRS_NOT_DRAWN)
        return
    await message.answer(
        T.PAIRS_CONFIRM + game_line(game),
        reply_markup=confirm_keyboard("pairs", game.id),
    )


@router.message(Command("publish"))
async def publish_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, allow_inactive=True)
    if resolved is None:
        return
    game, payload = resolved
    if not game.is_drawn:
        await message.answer(T.PUBLISH_NEED_DRAWN)
        return
    await message.answer(
        T.PUBLISH_CONFIRM + game_line(game),
        reply_markup=confirm_keyboard("publish", game.id),
    )


# --- завершение ---


@router.message(Command("close"))
async def close_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, allow_inactive=True)
    if resolved is None:
        return
    game, payload = resolved
    await message.answer(
        T.CLOSE_CONFIRM + game_line(game),
        reply_markup=confirm_keyboard("close", game.id),
    )


@router.message(Command("cancelgame"))
async def cancelgame_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, allow_inactive=True)
    if resolved is None:
        return
    game, payload = resolved
    await message.answer(
        T.CANCEL_CONFIRM + game_line(game),
        reply_markup=confirm_keyboard("cancelgame", game.id),
    )


# --- состав участников ---


@router.message(Command("add"))
async def add_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    roster: RosterService,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, takes_data=True)
    if resolved is None:
        return
    game, payload = resolved
    parts = payload.split(maxsplit=1)
    if not parts or not parts[0].isdigit():
        await message.answer(T.ADD_USAGE)
        return
    if not game.is_registration:
        await message.answer(T.ADD_CLOSED)
        return
    if game.reg_deadline is not None and game.reg_deadline < utcnow():
        await message.answer(T.ADD_DEADLINE)
        return
    user_id = int(parts[0])
    name = parts[1].strip() if len(parts) > 1 else str(user_id)
    status = await repo.join_atomic(game.id, user_id, name, None, MAX_PARTICIPANTS)
    refusal = {"already": T.ADD_EXISTS, "full": T.ADD_FULL, "closed": T.ADD_CLOSED}
    if status != "ok":
        await message.answer(refusal.get(status, T.GAME_NOT_FOUND))
        return
    count = await repo.count_participants(game.id)
    await message.answer(T.ADD_OK.format(name=T.e(name), count=count))
    await roster.announce(
        game.id, T.ROSTER_JOINED.format(name=name), skip_user_id=user_id
    )


@router.message(Command("kick"))
async def kick_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    roster: RosterService,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, takes_data=True)
    if resolved is None:
        return
    game, payload = resolved
    raw = payload.strip()
    if not raw:
        await message.answer(T.KICK_USAGE)
        return
    if not game.is_registration:
        await message.answer(T.KICK_CLOSED)
        return
    participant = await repo.find_participant(game.id, raw)
    if participant is None:
        await message.answer(T.KICK_NOT_FOUND)
        return
    if not await repo.leave_atomic(game.id, participant.user_id):
        await message.answer(T.KICK_CLOSED)
        return
    await message.answer(T.KICK_OK.format(name=T.e(participant.display_name)))
    await roster.announce(
        game.id,
        T.ROSTER_LEFT.format(name=participant.display_name),
        skip_user_id=participant.user_id,
    )


@router.message(Command("purge"))
async def purge_handler(
    message: Message,
    command: CommandObject,
    repo: GameRepository,
    settings: Settings,
) -> None:
    resolved = await _admin_game(message, repo, settings, command, allow_inactive=True)
    if resolved is None:
        return
    game, payload = resolved
    if game.is_active:
        await message.answer(T.PURGE_ACTIVE)
        return
    await message.answer(
        T.PURGE_CONFIRM.format(title=T.e(game.title)) + game_line(game),
        reply_markup=confirm_keyboard("purge", game.id),
    )


@router.message(Command("stats"))
async def stats_handler(
    message: Message,
    repo: GameRepository,
    settings: Settings,
) -> None:
    user = message.from_user
    if user is None or user.id not in settings.admin_ids:
        await message.answer(T.ADMIN_ONLY)
        return
    data = await repo.stats()
    games = data["games"]
    active = games.get("registration", 0) + games.get("drawn", 0)
    finished = games.get("finished", 0) + games.get("cancelled", 0)
    await message.answer(
        T.STATS.format(
            version=__version__,
            games=sum(games.values()),
            active=active,
            finished=finished,
            participants=data["participants"],
            joined=data["joined"],
            draws=data["draws"],
            failed=data["failed"],
        )
    )


# --- подтверждения ---


@router.callback_query(lambda q: (q.data or "").startswith(("confirm:", "cancel:")))
async def confirm_callback(
    query: CallbackQuery,
    service: GameService,
    repo: GameRepository,
    delivery: DeliveryService,
    settings: Settings,
) -> None:
    payload = (query.data or "").split(":")
    if len(payload) != 3:
        await query.answer()
        return
    verb, action, raw_id = payload
    if not raw_id.isdigit():
        await query.answer()
        return
    game = await repo.get_game(int(raw_id))
    if game is None:
        await query.answer(T.GAME_NOT_FOUND, show_alert=True)
        return
    if not is_admin(game, query.from_user.id, settings):
        await query.answer(T.ADMIN_ONLY, show_alert=True)
        return

    if verb == "cancel":
        await query.answer(T.CANCEL_ACK)
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001 - сообщение могло устареть
            pass
        return

    allowed = {
        "reset": {STATUS_DRAWN},
        "pairs": {STATUS_DRAWN},
        "publish": {STATUS_DRAWN},
        "close": {STATUS_REGISTRATION, STATUS_DRAWN},
        "cancelgame": {STATUS_REGISTRATION, STATUS_DRAWN},
        "purge": {STATUS_FINISHED, STATUS_CANCELLED},
    }
    if action not in allowed or game.status not in allowed[action]:
        await query.answer(T.STALE_BUTTON, show_alert=True)
        return

    await query.answer()
    participants = await repo.list_participants(game.id)
    if action == "reset":
        await service.reset_draw(game.id)
        await delivery.notify_many(
            [person.user_id for person in participants],
            T.DRAW_RESET_NOTIFY.format(title=T.e(game.title)),
        )
        in_group = query.message is not None and query.message.chat.type != "private"
        text = T.DRAW_RESET_DONE_GROUP if in_group else T.DRAW_RESET_DONE
    elif action == "pairs":
        pairs = await repo.list_pairs(game.id)
        lines = pairs_lines(participants, pairs, mention=False)
        body = T.PAIRS_HEADER.format(
            title=T.e(game.title), lines="\n".join(lines) or T.PAIRS_EMPTY
        )
        sent = await delivery.notify(query.from_user.id, body)
        text = T.PAIRS_SENT_DM if sent else T.SEND_FAILED
    elif action == "publish":
        pairs = await repo.list_pairs(game.id)
        lines = pairs_lines(participants, pairs, mention=True)
        body = T.PUBLISH_TEXT.format(
            title=T.e(game.title), lines="\n".join(lines) or "—"
        )
        if game.has_chat:
            sent = await delivery.notify(game.chat_id, body)
            text = T.PUBLISH_DONE if sent else T.SEND_FAILED
        else:
            # Бота в чате нет: отдаём готовый текст организатору для пересылки.
            sent = await delivery.notify(
                query.from_user.id, body + "\n\n" + T.PUBLISH_DM_NOTE
            )
            text = T.PUBLISH_DM_SENT if sent else T.SEND_FAILED
    elif action == "close":
        await repo.set_status(game.id, STATUS_FINISHED)
        done = T.CLOSE_DONE.format(title=T.e(game.title))
        if game.has_chat:
            same_chat = (
                query.message is not None and query.message.chat.id == game.chat_id
            )
            if same_chat:
                text = done
            else:
                await query.bot.send_message(game.chat_id, done)
                text = T.CLOSE_SENT_TO_CHAT
        else:
            await delivery.notify_many(
                [person.user_id for person in participants], done
            )
            text = T.CLOSE_DM_DONE.format(title=T.e(game.title))
    elif action == "cancelgame":
        await repo.set_status(game.id, STATUS_CANCELLED)
        await delivery.notify_many(
            [person.user_id for person in participants],
            T.CANCEL_NOTIFY.format(title=T.e(game.title)),
        )
        text = T.CANCEL_DONE.format(title=T.e(game.title))
    elif action == "purge":
        await repo.delete_game(game.id)
        text = T.PURGE_DONE.format(title=T.e(game.title))
    else:
        text = T.MSG_UNKNOWN

    try:
        await query.message.edit_reply_markup(reply_markup=None)
    except Exception:  # noqa: BLE001
        pass
    if query.message is not None:
        await query.message.answer(text)
