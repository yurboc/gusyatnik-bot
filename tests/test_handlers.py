"""Сквозной сценарий через Dispatcher с поддельной Telegram-сессией.

Проверяет связку роутеров, middleware, сервисов и БД без сети.
"""

from datetime import datetime, timezone

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.methods import DeleteWebhook, GetMe, GetUpdates, SendDocument, SendMessage
from aiogram.types import Chat, Message, Update, User

from config import Settings
from db.database import Database
from db.repositories import GameRepository
from bot_main import build_dispatcher


class MockSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.counter = 0

    async def close(self) -> None:
        return None

    async def stream_content(
        self, url, headers=None, timeout=30, chunk_size=65536, **kwargs
    ):
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, GetMe):
            return User(id=bot.id, is_bot=True, first_name="Гусь", username="gus_bot")
        if isinstance(method, (SendMessage, SendDocument)):
            self.counter += 1
            return Message(
                message_id=self.counter,
                date=datetime.now(timezone.utc),
                chat=Chat(id=getattr(method, "chat_id", 1), type="private"),
                text=getattr(method, "text", None),
            )
        if isinstance(method, DeleteWebhook):
            return True
        if isinstance(method, GetUpdates):
            return []
        return True

    def texts(self, chat_id=None):
        result = []
        for call in self.calls:
            if isinstance(call, SendMessage):
                if chat_id is None or call.chat_id == chat_id:
                    result.append(call.text or "")
        return result


def make_settings() -> Settings:
    from zoneinfo import ZoneInfo

    return Settings(
        bot_token="42:TEST",
        admin_ids=frozenset({1}),
        db_path=__import__("pathlib").Path("/tmp/unused.db"),
        log_level="INFO",
        timezone=ZoneInfo("Europe/Moscow"),
        reminders_enabled=False,
        reminder_tick_seconds=600,
    )


def make_message(update_id, user_id, chat_id, text, chat_type="private", name="Тест"):
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(timezone.utc),
            chat=Chat(id=chat_id, type=chat_type, title=None),
            from_user=User(id=user_id, is_bot=False, first_name=name),
            text=text,
        ),
    )


@pytest.fixture
async def app(tmp_path):
    settings = make_settings()
    db = Database(tmp_path / "app.db")
    await db.connect()
    bot = Bot(
        settings.bot_token,
        session=MockSession(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher, _ = build_dispatcher(settings, db, bot)
    yield dispatcher, bot, db, settings
    await db.close()
    await bot.session.close()


async def test_end_to_end(app):
    """Один прогон: создание → регистрация → жеребьёвка → вручение → экспорт."""
    dispatcher, bot, db, settings = app
    repo = GameRepository(db)
    update_id = 0

    async def send(user_id, chat_id, text, chat_type="private", name="Тест"):
        nonlocal update_id
        update_id += 1
        await dispatcher.feed_update(
            bot, make_message(update_id, user_id, chat_id, text, chat_type, name)
        )

    group_id = -1001
    # 1. Создание игры в чате клуба
    await send(1, group_id, "/newgame", "supergroup", "Организатор")
    await send(1, group_id, "Гусятник на Майские", "supergroup")
    await send(1, group_id, "1500", "supergroup")
    await send(1, group_id, "31.12 18:00", "supergroup")
    await send(1, group_id, "-", "supergroup")

    game = await repo.active_game_in_chat(group_id)
    assert game is not None
    assert game.title == "Гусятник на Майские"
    assert game.budget == "1500"
    invite_text = bot.session.texts(group_id)[-1]
    assert "Гусятник на Майские" in invite_text

    # 2. Регистрация трёх участников по deep-link
    for index, name in enumerate(["Аня", "Боря", "Вова"], start=1):
        update_id += 1
        await dispatcher.feed_update(
            bot,
            make_message(
                update_id, 100 + index, 100 + index, f"/start join_{game.invite_code}"
            ),
        )
    assert await repo.count_participants(game.id) == 3

    # 3. Пожелания
    await send(101, 101, "/wishes")
    await send(101, 101, "Термос и носки")
    await send(101, 101, "Люблю горы")
    anya = await repo.get_participant(game.id, 101)
    assert anya.wishes == "Термос и носки"
    assert anya.about == "Люблю горы"

    # 4. Жеребьёвка
    await send(1, group_id, "/draw", "supergroup")
    drawn = await repo.get_game(game.id)
    assert drawn.is_drawn
    assert len(await repo.list_pairs(game.id)) == 3
    task_messages = [text for text in bot.session.texts() if "Твой получатель" in text]
    assert len(task_messages) == 3

    # 5. Экспорт — только организатору в личку
    await send(1, group_id, "/export", "supergroup")
    documents = [c for c in bot.session.calls if isinstance(c, SendDocument)]
    assert len(documents) == 1
    assert documents[0].chat_id == 1

    # 6. Отметка вручения и уведомление дарителю
    pairs = await repo.list_pairs(game.id)
    pair = pairs[0]
    receiver = await repo.get_participant_by_id(pair.receiver_id)
    giver = await repo.get_participant_by_id(pair.giver_id)
    await send(receiver.user_id, receiver.user_id, "/received")
    refreshed = await repo.get_participant_by_id(receiver.id)
    assert refreshed.received_at is not None
    notices = [
        text for text in bot.session.texts(giver.user_id) if "подарок дошёл" in text
    ]
    assert notices

    # 7. Анонимный вопрос получателю
    await send(giver.user_id, giver.user_id, "/ask Что любишь?")
    assert any(
        "Анонимное сообщение" in text for text in bot.session.texts(receiver.user_id)
    )

    # 8. Посторонний не получает экспорт
    second = await repo.create_game(
        chat_id=-1002, title="Вторая игра", created_by=1, invite_code="CODE2345"
    )
    before = len([c for c in bot.session.calls if isinstance(c, SendDocument)])
    await send(777, -1002, "/export", "supergroup", "Чужой")
    after = len([c for c in bot.session.calls if isinstance(c, SendDocument)])
    assert before == after
    assert "организатора" in bot.session.texts(-1002)[-1]
    assert second.id != game.id
