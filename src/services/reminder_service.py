"""Фоновые напоминания: свой asyncio-цикл, идемпотентность через таблицу."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from aiogram import Bot

from const import text as T
from const.limits import STATUS_DRAWN, STATUS_REGISTRATION
from db.repositories import GameRepository
from domain.models import Game, format_datetime, utcnow
from services.delivery_service import DeliveryService

logger = logging.getLogger(__name__)

WISHES_WINDOW = timedelta(hours=24)
EVENT_WINDOW = timedelta(hours=24)
EVENT_SOON_WINDOW = timedelta(hours=3)


class ReminderService:
    def __init__(self, bot: Bot, repo: GameRepository, delivery: DeliveryService, tz):
        self.bot = bot
        self.repo = repo
        self.delivery = delivery
        self.tz = tz

    @staticmethod
    def _in_window(target, now, window: timedelta) -> bool:
        if target is None:
            return False
        delta = target - now
        return timedelta(0) < delta <= window

    async def tick(self) -> None:
        now = utcnow()
        for game in await self.repo.list_games_by_status(
            STATUS_REGISTRATION, STATUS_DRAWN
        ):
            try:
                if game.status == STATUS_REGISTRATION:
                    await self._registration_tick(game, now)
                else:
                    await self._event_tick(game, now)
            except Exception:  # noqa: BLE001 - напоминание не должно ронять бота
                logger.exception("Напоминание по игре %s упало", game.id)

    async def _registration_tick(self, game: Game, now) -> None:
        if not self._in_window(game.reg_deadline, now, WISHES_WINDOW):
            return
        kind = "wishes_24h"
        if await self.repo.reminder_sent(game.id, kind):
            return
        participants = await self.repo.participants_without_wishes(game.id)
        message = T.REMIND_WISHES.format(title=T.e(game.title))
        sent = await self.delivery.notify_many(
            [p.user_id for p in participants], message
        )
        await self.repo.mark_reminder(game.id, kind)
        logger.info("Напоминание о пожеланиях, игра %s: %s", game.id, sent)

    async def _event_tick(self, game: Game, now) -> None:
        if game.event_at is None:
            return
        participants = await self.repo.list_participants(game.id)
        if not participants:
            return
        user_ids = [p.user_id for p in participants]

        if self._in_window(game.event_at, now, EVENT_SOON_WINDOW):
            kind = "event_3h"
            window_text = T.REMIND_EVENT_SOON
        elif self._in_window(game.event_at, now, EVENT_WINDOW):
            kind = "event_24h"
            window_text = T.REMIND_EVENT
        else:
            return

        if await self.repo.reminder_sent(game.id, kind):
            return
        message = window_text.format(
            title=T.e(game.title), when=format_datetime(game.event_at, self.tz)
        )
        sent = await self.delivery.notify_many(user_ids, message)
        await self.repo.mark_reminder(game.id, kind)
        logger.info("Напоминание %s, игра %s: %s", kind, game.id, sent)


async def reminder_loop(service: ReminderService, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await service.tick()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Тик напоминаний упал")
