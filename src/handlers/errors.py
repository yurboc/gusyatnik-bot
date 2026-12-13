"""Последний рубеж: логируем ошибку и не роняем процесс."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import ErrorEvent

from const import text as T

logger = logging.getLogger(__name__)
router = Router(name=__name__)


@router.errors()
async def error_handler(event: ErrorEvent) -> bool:
    logger.exception("Необработанная ошибка при обработке апдейта: %s", event.exception)
    update = event.update
    message = update.message or (
        update.callback_query.message if update.callback_query else None
    )
    try:
        if message is not None:
            await message.answer(T.ERROR_TEXT)
        elif update.callback_query is not None:
            await update.callback_query.answer(T.ERROR_TEXT, show_alert=True)
    except Exception:  # noqa: BLE001 - уже падаем, молча
        logger.debug("Не смог сообщить об ошибке пользователю")
    return True
