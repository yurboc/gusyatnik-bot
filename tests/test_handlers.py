"""Сквозной сценарий через Dispatcher с поддельной Telegram-сессией.

Проверяет связку роутеров, middleware, сервисов и БД без сети.
"""

from datetime import datetime, timezone

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.methods import (
    DeleteWebhook,
    GetMe,
    GetUpdates,
    SendDocument,
    SendMessage,
)
from aiogram.types import CallbackQuery, Chat, Message, Update, User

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


def make_callback(update_id, user_id, chat_id, data, text="кнопка"):
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=User(id=user_id, is_bot=False, first_name="Тест"),
            chat_instance="test",
            data=data,
            message=Message(
                message_id=update_id,
                date=datetime.now(timezone.utc),
                chat=Chat(id=chat_id, type="private"),
                text=text,
            ),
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
    dispatcher, _ = build_dispatcher(settings, db, bot, throttle_interval=0.0)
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

    # 0. Версия и статистика доступны
    await send(1, 1, "/version")
    assert "Гусятник" in bot.session.texts(1)[-1]
    await send(1, 1, "/stats")
    assert "Игр создано" in bot.session.texts(1)[-1]

    # 1. Создание игры в чате клуба
    await send(1, group_id, "/newgame", "supergroup", "Организатор")
    prompts = [
        call
        for call in bot.session.calls
        if isinstance(call, SendMessage)
        and call.chat_id == group_id
        and call.reply_markup is not None
    ]
    assert prompts, "в группе вопросы диалога должны идти с ForceReply"
    assert prompts[-1].reply_markup.selective is True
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

    # 2b. Любой участник видит полный список без пожеланий и пар
    await send(101, 101, "/members")
    roster = bot.session.texts(101)[-1]
    assert "Участников: 3" in roster
    assert "1. Тест" in roster and "3. Тест" in roster
    assert "пожелания" not in roster.lower()

    # 2c. В общем чате не показываем организаторские команды
    await send(101, group_id, "/help", "supergroup")
    group_help = bot.session.texts(group_id)[-1]
    assert "Организаторские команды" in group_help
    assert "/draw" not in group_help and "/newgame" not in group_help

    await send(101, group_id, "/start", "supergroup")
    group_start = bot.session.texts(group_id)[-1]
    assert "в личке" in group_start and "/newgame" not in group_start

    # 2d. Меню группы по-прежнему содержит команды организатора
    from bot_main import GROUP_MENU  # noqa: PLC0415 - проверяем константу

    assert "draw" in {command.command for command in GROUP_MENU}

    # 2e. Ручное управление составом: user_id не путается с номером игры
    await send(1, group_id, "/add 555 Петя", "supergroup")
    assert await repo.count_participants(game.id) == 4
    assert (await repo.get_participant(game.id, 555)).display_name == "Петя"

    await send(1, group_id, "/kick 555", "supergroup")
    assert await repo.count_participants(game.id) == 3

    await send(1, group_id, "/exclude 101 102", "supergroup")
    assert (
        "запрет" in bot.session.texts(group_id)[-1].lower()
        or len(await repo.list_exclusions(game.id)) == 1
    )
    assert len(await repo.list_exclusions(game.id)) == 1
    await send(1, group_id, "/unexclude 101 102", "supergroup")
    assert await repo.list_exclusions(game.id) == []

    # 2f. /ask в общем чате отклоняется: анонимность не теряется
    await send(101, group_id, "/ask Привет", "supergroup")
    assert "только в личке" in bot.session.texts(group_id)[-1]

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

    # 4b. Распределение по умолчанию не показывается: только по подтверждению
    await send(1, group_id, "/pairs", "supergroup")
    assert "Показать распределение" in bot.session.texts(group_id)[-1]
    update_id += 1
    await dispatcher.feed_update(
        bot, make_callback(update_id, 1, group_id, f"confirm:pairs:{game.id}")
    )
    assert any("Пары в игре" in text for text in bot.session.texts(1))

    # 4c. Удалённые команды молчат: ни ответа, ни меню
    before = len(bot.session.calls)
    for removed in ("/received", "/reveal", "/export", "/export full"):
        await send(1, group_id, removed, "supergroup")
    assert len(bot.session.calls) == before

    pairs = await repo.list_pairs(game.id)
    pair = pairs[0]
    receiver = await repo.get_participant_by_id(pair.receiver_id)
    giver = await repo.get_participant_by_id(pair.giver_id)

    # 7. Анонимный вопрос получателю: отвечать нужно /hint, а не /ask
    await send(giver.user_id, giver.user_id, "/ask Что любишь?")
    incoming = [t for t in bot.session.texts(receiver.user_id) if "Анонимное" in t]
    assert incoming and "/hint" in incoming[-1]
    assert "дар" in incoming[-1]

    # Обратное направление: получатель намекает дарителю — ответ /ask
    await send(receiver.user_id, receiver.user_id, "/hint Мне бы термос")
    back = [t for t in bot.session.texts(giver.user_id) if "Анонимное" in t]
    assert back and "/ask" in back[-1]

    # 8. Посторонний не получает распределение
    second = await repo.create_game(
        chat_id=-1002, title="Вторая игра", created_by=1, invite_code="CODE2345"
    )
    await send(777, -1002, "/pairs", "supergroup", "Чужой")
    assert "организатора" in bot.session.texts(-1002)[-1]
    assert not any("Пары в игре" in text for text in bot.session.texts(-1002))
    assert second.id != game.id

    # 9. Игра из лички: приглашение отдаётся организатору, в чат бот не пишет
    await send(1, 1, "/newgame")
    dm_title_prompt = [
        call
        for call in bot.session.calls
        if isinstance(call, SendMessage)
        and call.chat_id == 1
        and "Как назовём" in (call.text or "")
    ]
    assert dm_title_prompt and dm_title_prompt[-1].reply_markup is None
    await send(1, 1, "Личный гусятник")
    await send(1, 1, "-")
    await send(1, 1, "-")
    await send(1, 1, "-")

    dm_game = await repo.last_game_of_admin(1)
    assert dm_game is not None and dm_game.chat_id == 0
    assert dm_game.has_chat is False
    dm_texts = bot.session.texts(1)
    invite, organizer_note = dm_texts[-2], dm_texts[-1]
    assert "join_" in invite and "Собираем гусятник" in invite
    assert "<code>" not in invite  # ссылка должна остаться кликабельной
    assert "/draw" not in invite  # карточка для пересылки — без инструкций
    assert "Ты организатор" in organizer_note
    assert "/draw" in organizer_note

    for offset, name in enumerate(["Даша", "Егор", "Женя"], start=200):
        update_id += 1
        await dispatcher.feed_update(
            bot,
            make_message(
                update_id, offset, offset, f"/start join_{dm_game.invite_code}"
            ),
        )
    assert await repo.count_participants(dm_game.id) == 3

    await send(1, 1, f"/draw #{dm_game.id}")
    assert (await repo.get_game(dm_game.id)).is_drawn

    # 10. Публикация итогов уходит организатору, а не в чат с id 0
    await send(1, 1, f"/publish #{dm_game.id}")
    update_id += 1
    await dispatcher.feed_update(
        bot, make_callback(update_id, 1, 1, f"confirm:publish:{dm_game.id}")
    )
    admin_texts = bot.session.texts(1)
    assert any("Итоги гусятника" in text for text in admin_texts)
    assert any("Перешли это сообщение" in text for text in admin_texts)

    # 11. Вторая игра в личке: команды без номера не угадывают, а спрашивают
    await send(1, 1, "/newgame")
    await send(1, 1, "Вторая личная")
    await send(1, 1, "-")
    await send(1, 1, "-")
    await send(1, 1, "-")
    second_dm = await repo.active_games_of_admin(1)
    assert len(second_dm) >= 2
    new_game_id = max(game.id for game in second_dm)

    await send(1, 1, "/draw")
    assert "несколько активных игр" in bot.session.texts(1)[-1]
    assert (await repo.get_game(new_game_id)).is_registration
