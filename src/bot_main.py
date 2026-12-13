"""Точка входа: сборка зависимостей и запуск long polling."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import Settings, load_settings
from db.database import Database
from db.repositories import GameRepository
from fsm.sqlite_storage import SQLiteStorage
from handlers import admin, common, game, errors, registration
from middleware.app import AppMiddleware
from services.delivery_service import DeliveryService
from services.game_service import GameService
from services.reminder_service import ReminderService, reminder_loop

logger = logging.getLogger(__name__)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


def build_dispatcher(
    settings: Settings, db: Database, bot: Bot
) -> tuple[Dispatcher, DeliveryService]:
    repo = GameRepository(db)
    service = GameService(db)
    delivery = DeliveryService(bot, settings.timezone)

    dispatcher = Dispatcher(storage=SQLiteStorage(db))
    middleware = AppMiddleware(db, settings, service, repo, delivery)
    dispatcher.message.outer_middleware(middleware)
    dispatcher.callback_query.outer_middleware(middleware)

    dispatcher.include_router(common.router)
    dispatcher.include_router(registration.router)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(game.router)
    dispatcher.include_router(errors.router)
    return dispatcher, delivery


async def run(check_only: bool = False) -> int:
    settings = load_settings(require_token=not check_only)
    setup_logging(settings.log_level)
    logger.info("Запуск: БД %s, часовой пояс %s", settings.db_path, settings.timezone)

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
