"""Точка входа: сборка зависимостей и запуск long polling."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats
from aiogram.types import BotCommandScopeDefault

from config import Settings, load_settings
from db.database import Database
from db.repositories import GameRepository
from fsm.sqlite_storage import SQLiteStorage
from handlers import admin, common, game, errors, registration
from middleware.app import AppMiddleware
from middleware.throttle import ThrottleMiddleware
from services.delivery_service import DeliveryService
from services.game_service import GameService
from services.reminder_service import ReminderService, reminder_loop
from services.roster_service import RosterService
from version import __version__

logger = logging.getLogger(__name__)

PARTICIPANT_COMMANDS = [
    BotCommand(command="start", description="Приветствие и вход по ссылке"),
    BotCommand(command="wishes", description="Пожелания к подарку"),
    BotCommand(command="status", description="Мои игры"),
    BotCommand(command="members", description="Список участников игры"),
    BotCommand(command="ask", description="Анонимно написать получателю"),
    BotCommand(command="hint", description="Анонимно намекнуть дарителю"),
    BotCommand(command="received", description="Подарок получен"),
    BotCommand(command="reveal", description="Раскрыть себя получателю"),
    BotCommand(command="leave", description="Выйти из игры до жеребьёвки"),
    BotCommand(command="help", description="Справка"),
]

ORGANIZER_COMMANDS = [
    BotCommand(command="newgame", description="Создать игру (чат или личка)"),
    BotCommand(command="exclude", description="Запретить обмен между двумя"),
    BotCommand(command="exclusions", description="Список запретов"),
    BotCommand(command="draw", description="Провести жеребьёвку"),
    BotCommand(command="pairs", description="Распределение (с подтверждением)"),
    BotCommand(command="export", description="CSV состава (full — с парами)"),
    BotCommand(command="publish", description="Опубликовать итоги"),
    BotCommand(command="close", description="Завершить игру"),
    BotCommand(command="cancelgame", description="Отменить игру"),
]

PRIVATE_MENU = PARTICIPANT_COMMANDS + ORGANIZER_COMMANDS
# В общем чате показываем только то, что доступно любому участнику:
# иначе люди жмут «Создать игру» или «Жеребьёвка» и получают отказ.
GROUP_MENU = [
    BotCommand(command="members", description="Список участников игры"),
    BotCommand(command="help", description="Справка"),
]


async def setup_commands(bot: Bot) -> None:
    """Меню команд в клиенте: участнику и организатору — разное."""
    try:
        await bot.set_my_commands(PRIVATE_MENU, scope=BotCommandScopeDefault())
        await bot.set_my_commands(GROUP_MENU, scope=BotCommandScopeAllGroupChats())
    except TelegramAPIError:
        logger.warning("Не удалось обновить меню команд", exc_info=True)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


def build_dispatcher(
    settings: Settings,
    db: Database,
    bot: Bot,
    throttle_interval: float = 0.6,
) -> tuple[Dispatcher, DeliveryService]:
    repo = GameRepository(db)
    service = GameService(db)
    delivery = DeliveryService(bot, settings.timezone)

    dispatcher = Dispatcher(storage=SQLiteStorage(db))
    roster = RosterService(repo, delivery)
    middleware = AppMiddleware(db, settings, service, repo, delivery, roster)
    dispatcher.message.outer_middleware(middleware)
    dispatcher.callback_query.outer_middleware(middleware)
    # Только колбэки: двойной клик по кнопке не должен повторять действие.
    # На текстовые сообщения лимит не ставим — иначе можно потерять пожелания.
    dispatcher.callback_query.middleware(ThrottleMiddleware(throttle_interval))

    dispatcher.include_router(common.router)
    dispatcher.include_router(registration.router)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(game.router)
    dispatcher.include_router(errors.router)
    return dispatcher, delivery


async def run(check_only: bool = False) -> int:
    settings = load_settings(require_token=not check_only)
    setup_logging(settings.log_level)
    logger.info(
        "Гусятник %s: БД %s, часовой пояс %s",
        __version__,
        settings.db_path,
        settings.timezone,
    )

    db = Database(settings.db_path)
    await db.connect()

    if check_only:
        logger.info("Проверка конфигурации и схемы БД прошла успешно")
        await db.close()
        return 0

    bot = Bot(
        settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher, _ = build_dispatcher(settings, db, bot)

    reminder_task = None
    if settings.reminders_enabled:
        reminder = ReminderService(
            bot,
            GameRepository(db),
            DeliveryService(bot, settings.timezone),
            settings.timezone,
        )
        reminder_task = asyncio.create_task(
            reminder_loop(reminder, settings.reminder_tick_seconds)
        )

    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await setup_commands(bot)
        await dispatcher.start_polling(
            bot, allowed_updates=dispatcher.resolve_used_update_types()
        )
    finally:
        if reminder_task is not None:
            reminder_task.cancel()
            try:
                await reminder_task
            except asyncio.CancelledError:
                pass
        await bot.session.close()
        await db.close()
        logger.info("Остановлено")
    return 0


def main() -> None:
    check_only = "--check" in sys.argv
    try:
        code = asyncio.run(run(check_only=check_only))
    except KeyboardInterrupt:
        code = 0
    raise SystemExit(code)


if __name__ == "__main__":
    main()
