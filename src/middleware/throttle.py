"""Антифлуд: не больше одного действия в интервал на пользователя."""

from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject

MAX_TRACKED_USERS = 5000


class ThrottleMiddleware(BaseMiddleware):
    def __init__(self, interval: float = 0.6):
        self.interval = interval
        self._last_seen: Dict[int, float] = {}

    def allow(self, user_id: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        last = self._last_seen.get(user_id)
        if last is not None and now - last < self.interval:
            return False
        self._last_seen[user_id] = now
        if len(self._last_seen) > MAX_TRACKED_USERS:
            cutoff = now - self.interval * 10
            self._last_seen = {
                uid: seen for uid, seen in self._last_seen.items() if seen >= cutoff
            }
        return True

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is not None and not self.allow(user.id):
            # Двойной клик по кнопке: гасим «часики», команду не повторяем.
            if isinstance(event, CallbackQuery):
                await event.answer()
            return None
        return await handler(event, data)
