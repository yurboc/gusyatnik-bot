"""Фоновые напоминания: свой asyncio-цикл, идемпотентность через таблицу.

У окон есть запас «опоздания»: если бот лежал в момент «за 24 часа»,
напоминание уйдёт при первом тике после запуска, а не потеряется.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from aiogram import Bot

from const import text as T
from const.limits import MIN_PARTICIPANTS, STATUS_DRAWN, STATUS_REGISTRATION
from db.repositories import GameRepository
from domain.models import Game, format_datetime, utcnow
from services.delivery_service import DeliveryService

logger = logging.getLogger(__name__)

WISHES_WINDOW = timedelta(hours=24)
EVENT_WINDOW = timedelta(hours=24)
EVENT_SOON_WINDOW = timedelta(hours=3)
# Сколько ещё шлём, если окно уже прошло (бот лежал).
LATE_GRACE = timedelta(hours=6)


class ReminderService:
    def __init__(self, bot: Bot, repo: GameRepository, delivery: DeliveryService, tz):
        self.bot = bot
        self.repo = repo
        self.delivery = delivery
        self.tz = tz
        self._last_prune = None

    @staticmethod
    def _in_window(
        target, now, window: timedelta, late: timedelta = timedelta(0)
    ) -> bool:
        if target is None:
            return False
        delta = target - now
        return -late < delta <= window

    async def tick(self) -> None:
        now = utcnow()
        if self._last_prune is None or (now - self._last_prune) >= timedelta(days=1):
            try:
                removed = await self.repo.prune_fsm_states(days=30)
                self._last_prune = now
                if removed:
                    logger.info("Удалено брошенных диалогов FSM: %s", removed)
            except Exception:  # noqa: BLE001 - чистка не должна ронять тик
                logger.exception("Не удалось почистить fsm_states")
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
        await self._deadline_tick(game, now)
        if not self._in_window(game.reg_deadline, now, WISHES_WINDOW, LATE_GRACE):
            return
        kind = "wishes_24h"
        if await self.repo.reminder_sent(game.id, kind):
            return
        participants = await self.repo.participants_without_wishes(game.id)
        if not participants:
            return
        message = T.REMIND_WISHES.format(title=T.e(game.title))
        sent = await self.delivery.notify_many(
            [p.user_id for p in participants], message
        )
        if sent:
            await self.repo.mark_reminder(game.id, kind)
        logger.info("Напоминание о пожеланиях, игра %s: %s", game.id, sent)

    async def _deadline_tick(self, game: Game, now) -> None:
        """Дедлайн прошёл — говорим организатору, что пора жать /draw."""
        if game.reg_deadline is None or game.reg_deadline > now:
            return
        kind = "deadline_passed"
        if await self.repo.reminder_sent(game.id, kind):
            return
        count = await self.repo.count_participants(game.id)
        template = (
            T.REMIND_DEADLINE_ADMIN
            if count >= MIN_PARTICIPANTS
            else T.REMIND_DEADLINE_FEW
        )
        delivered = await self.delivery.notify(
            game.created_by,
            template.format(title=T.e(game.title), count=count),
        )
        if delivered:
            await self.repo.mark_reminder(game.id, kind)
        logger.info("Дедлайн регистрации игры %s: %s участников", game.id, count)

    async def _event_tick(self, game: Game, now) -> None:
        if game.event_at is None:
            return
        participants = await self.repo.list_participants(game.id)
        if not participants:
            return
        user_ids = [p.user_id for p in participants]

        if self._in_window(game.event_at, now, EVENT_SOON_WINDOW, LATE_GRACE):
            kind = "event_3h"
            window_text = T.REMIND_EVENT_SOON
        elif self._in_window(game.event_at, now, EVENT_WINDOW, LATE_GRACE):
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
        if sent:
            await self.repo.mark_reminder(game.id, kind)
        logger.info("Напоминание %s, игра %s: %s", kind, game.id, sent)


async def reminder_loop(service: ReminderService, interval: int) -> None:
    while True:
        try:
            await service.tick()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Тик напоминаний упал")
        await asyncio.sleep(interval)
