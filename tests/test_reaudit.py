"""Регрессии по повторному аудиту (R-01…R-13): через реальные роутеры и БД."""

import asyncio
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.methods import SendMessage

from bot_main import build_dispatcher
from const import text as T
from db.database import Database
from db.repositories import GameRepository
from handlers import admin, common, errors, game, registration
from services.delivery_service import DeliveryService
from services.game_service import GameService
from services.roster_service import RosterService
from test_handlers import MockSession, make_callback, make_message, make_settings

ROOT = Path(__file__).resolve().parent.parent
ORG = 5  # обычный организатор, не глобальный админ


class StrictSession(MockSession):
    """Как Telegram: не принимает сообщения длиннее 4096 символов."""

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            if len(re.sub(r"<[^>]+>", "", method.text)) > 4096:
                raise TelegramBadRequest(method=method, message="too long")
        return await super().make_request(bot, method, timeout)


class App:
    def __init__(self, db):
        for module in (common, registration, admin, game, errors):
            module.router._parent_router = None  # роутеры модульные
        self.session = StrictSession()
        self.bot = Bot(
            "42:TEST",
            session=self.session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        self.dp, _ = build_dispatcher(
            make_settings(), db, self.bot, throttle_interval=0.0
        )
        self.db = db
        self.repo = GameRepository(db)
        self.service = GameService(db)
        self.n = 0

    async def send(self, user_id, text, chat=None, chat_type="private"):
        self.n += 1
        update = make_message(self.n, user_id, chat or user_id, text, chat_type)
        await self.dp.feed_update(self.bot, update)

    async def press(self, user_id, data):
        self.n += 1
        await self.dp.feed_update(
            self.bot, make_callback(self.n, user_id, user_id, data)
        )

    def messages(self, chat_id=None):
        return [
            call
            for call in self.session.calls
            if isinstance(call, SendMessage) and chat_id in (None, call.chat_id)
        ]

    def last(self, chat_id):
        return self.messages(chat_id)[-1].text

    async def game(self, title="G", count=3, chat=0, names=None):
        created = await self.service.create_game(
            chat_id=chat, title=title, created_by=ORG
        )
        for i in range(count):
            user_id = 1000 * created.id + i
            name = names(i) if names else f"P{i}"
            await self.service.join(created.invite_code, user_id, name)
        return await self.repo.get_game(created.id)

    async def status(self, game_id):
        return (await self.repo.get_game(game_id)).status


@pytest.fixture
def app(db):
    return App(db)


def buttons(message):
    markup = message.reply_markup
    return [b.callback_data for row in markup.inline_keyboard for b in row]


# --- R-01: номер игры ---


@pytest.mark.parametrize("form", ["{id}", "#{id}"])
@pytest.mark.parametrize("command", ["close", "cancelgame"])
async def test_number_selects_that_game(app, command, form):
    wanted = await app.game("Нужная")
    await app.game("Другая")
    await app.send(ORG, f"/{command} " + form.format(id=wanted.id))
    reply = app.messages(ORG)[-1]
    assert f"confirm:{command}:{wanted.id}" in buttons(reply)
    assert "Нужная" in reply.text and f"#{wanted.id}" in reply.text


async def test_number_of_finished_game_never_falls_back_to_active(app):
    finished = await app.game("Старая")
    await app.repo.set_status(finished.id, "finished")
    other = await app.game("Другая")
    await app.send(ORG, f"/draw {finished.id}")
    assert await app.status(other.id) == "registration"
    await app.send(ORG, f"/purge {finished.id}")
    assert f"confirm:purge:{finished.id}" in buttons(app.messages(ORG)[-1])


@pytest.mark.parametrize("command", ["draw", "close", "purge", "pairs"])
async def test_unknown_argument_is_rejected_not_ignored(app, command):
    only = await app.game()
    await app.send(ORG, f"/{command} абв")
    assert app.messages(ORG)[-1].reply_markup is None
    assert await app.status(only.id) == "registration"
    assert f"/{command}" in app.last(ORG)


def test_hints_use_hash_form():
    for template in (T.CHOOSE_GAME_ADMIN, T.NO_ACTIVE_GAME, T.ORGANIZER_DM_HELP):
        assert not re.search(r"/(draw|pairs) (\d|\{game_id\})", template)


# --- R-02: гонки ---


async def test_join_during_draw_keeps_every_pair_deliverable(app):
    current = await app.game(count=4)
    result, _ = await asyncio.gather(
        app.service.draw(current.id),
        app.service.join(current.invite_code, 9999, "Поздний"),
    )
    assert len(result.pairs) == len(await app.repo.list_pairs(current.id))


async def test_kick_cannot_remove_after_draw(app):
    current = await app.game(count=4)
    await app.service.draw(current.id)
    victim = (await app.repo.list_participants(current.id))[0]
    assert not await app.repo.leave_atomic(current.id, victim.user_id)
    assert len(await app.repo.list_pairs(current.id)) == 4


# --- R-04: диалог в группе ---


async def test_group_prompts_reply_to_the_organizer(app):
    for text in ("/newgame", "Название", "-", "-"):
        await app.send(ORG, text, chat=-7, chat_type="supergroup")
        prompt = app.messages(-7)[-1]
        assert prompt.reply_markup.selective
        assert prompt.reply_parameters.message_id == app.n


@pytest.mark.parametrize("step", [1, 2, 3, 4])
async def test_newgame_steps_require_text(app, step):
    for text in ["/newgame", "Название", "-", "-"][:step]:
        await app.send(ORG, text)
    await app.send(ORG, None)
    assert app.last(ORG) == T.TEXT_ONLY


# --- R-05: длинные сообщения ---


async def test_pairs_and_publish_are_split(app):
    current = await app.game(count=200, names=lambda i: f"Фамилия-Имя участника {i}")
    await app.service.draw(current.id)
    for action in ("pairs", "publish"):
        before = len(app.messages(ORG))
        await app.press(ORG, f"confirm:{action}:{current.id}")
        sent = [m.text for m in app.messages(ORG)[before:]]
        assert "".join(sent).count(" → ") == 200, action
        assert T.ERROR_TEXT not in sent


# --- R-10: повторы и объединение рассылок ---


class FlakyBot:
    def __init__(self, fail_on):
        self.fail_on = fail_on
        self.calls = 0
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        self.calls += 1
        if self.calls == self.fail_on:
            raise TelegramRetryAfter(
                method=SendMessage(chat_id=1, text="x"), message="429", retry_after=0
            )
        self.sent.append(text)


async def test_retry_does_not_repeat_delivered_chunks():
    bot = FlakyBot(fail_on=2)
    body = "\n".join(f"строка {i:05d}" for i in range(900))
    assert await DeliveryService(bot, timezone.utc).notify(1, body)
    assert "\n".join(bot.sent) == body


class SlowDelivery:
    def __init__(self):
        self.bodies = []

    async def notify_many(self, user_ids, message):
        self.bodies.append(message)
        await asyncio.sleep(0.05)
        return len(user_ids)


async def test_roster_burst_is_coalesced(app):
    current = await app.game(count=3)
    delivery = SlowDelivery()
    roster = RosterService(app.repo, delivery)
    await asyncio.gather(
        *[roster.announce(current.id, f"событие {i}") for i in range(10)]
    )
    assert len(delivery.bodies) == 2
    assert all(f"событие {i}" in "".join(delivery.bodies) for i in range(10))


# --- R-08: права на файлы ---


async def test_database_file_is_private(tmp_path):
    path = tmp_path / "data" / "bot.db"
    database = Database(path)
    await database.connect()
    await database.close()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_backup_is_private(tmp_path):
    sys.path.insert(0, str(ROOT / "deploy"))
    import sqlite3

    import backup

    source = tmp_path / "bot.db"
    sqlite3.connect(source).execute("CREATE TABLE t (x)").connection.close()
    target = backup.make_backup(source, tmp_path / "backups", keep=2)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700


# --- R-07, R-09 ---


def test_changelog_page_links_have_no_whitespace():
    html = (ROOT / "docs" / "changelog.html").read_text(encoding="utf-8")
    assert not [link for link in re.findall(r'href="([^"]*)"', html) if " " in link]
    assert not re.search(r'href="[^"]*\n', html)


def test_no_server_address_in_tracked_files():
    for name in ("deploy/backup.sh", "CHANGELOG.md", "docs/changelog.html"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text), name


# --- R-13 ---


async def test_leave_without_games(app):
    await app.send(77, "/leave")
    assert app.last(77) == T.LEAVE_NO_GAME


async def test_wishes_can_be_kept_or_cleared(app):
    current = await app.game(count=1)
    user_id = 1000 * current.id
    participant = await app.repo.get_participant(current.id, user_id)
    await app.repo.update_profile(participant.id, "старое", "о себе", replace=True)
    for text in ("/wishes", "-", "/skip"):
        await app.send(user_id, text)
    saved = await app.repo.get_participant(current.id, user_id)
    assert (saved.wishes, saved.about) == (None, "о себе")


async def test_past_date_has_its_own_message(app):
    for text in ("/newgame", "Название", "-"):
        await app.send(ORG, text)
    await app.send(ORG, f"20.12.{datetime.now().year - 1}")
    assert app.last(ORG) == T.PAST_DATE
