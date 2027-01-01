"""Рассылка заданий в личку и уведомления участникам."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
    TelegramRetryAfter,
)

from const import text as T
from domain.models import Game, Participant, format_datetime
from domain.textsplit import split_message

logger = logging.getLogger(__name__)


@dataclass
class DeliveryReport:
    delivered: int = 0
    failed: List[Participant] = field(default_factory=list)

    @property
    def failed_names(self) -> str:
        return ", ".join(p.display_name for p in self.failed)


def task_text(game: Game, receiver: Participant, tz) -> str:
    username = f" {receiver.mention}" if receiver.username else ""
    about = T.e(receiver.about) if receiver.about else f"<i>{T.TASK_NO_ABOUT}</i>"
    wishes = T.e(receiver.wishes) if receiver.wishes else f"<i>{T.TASK_NO_WISHES}</i>"
    budget = T.TASK_BUDGET.format(budget=T.e(game.budget)) if game.budget else ""
    event = (
        T.TASK_EVENT.format(event_at=format_datetime(game.event_at, tz))
        if game.event_at
        else ""
    )
    return T.TASK_MESSAGE.format(
        game=f"{T.e(game.title)} · #{game.id}",
        name=T.e(receiver.display_name),
        username=username,
        about=about,
        wishes=wishes,
        budget=budget,
        event=event,
        ask_cmd=f"/ask #{game.id}",
    )


class DeliveryService:
    def __init__(self, bot: Bot, tz):
        self.bot = bot
        self.tz = tz

    async def send_task(
        self, game: Game, giver: Participant, receiver: Participant
    ) -> bool:
        payload = task_text(game, receiver, self.tz)
        for _attempt in (1, 2):
            try:
                await self.bot.send_message(giver.user_id, payload)
                return True
            except TelegramRetryAfter as exc:
                # Telegram просит подождать — обычно при массовой рассылке.
                wait = min(exc.retry_after, 30)
                logger.info("Лимит Telegram: жду %s с и повторяю", wait)
                await asyncio.sleep(wait + 0.2)
            except TelegramNetworkError as exc:
                logger.warning(
                    "Сетевая ошибка при выдаче задания %s: %s", giver.user_id, exc
                )
                await asyncio.sleep(1.0)
            except TelegramAPIError as exc:
                logger.warning(
                    "Не доставил задание участнику %s (%s): %s",
                    giver.display_name,
                    giver.user_id,
                    exc,
                )
                return False
        return False

    async def send_tasks(
        self, game: Game, pairs: Sequence[Tuple[Participant, Participant]]
    ) -> DeliveryReport:
        report = DeliveryReport()
        for giver, receiver in pairs:
            if await self.send_task(game, giver, receiver):
                report.delivered += 1
            else:
                report.failed.append(giver)
            # ~25 сообщений в секунду: ниже общего лимита Telegram (30/с).
            await asyncio.sleep(0.04)
        logger.info(
            "Задания игры %s: доставлено %s, не доставлено %s",
            game.id,
            report.delivered,
            len(report.failed),
        )
        return report

    async def notify(self, user_id: int, message: str, reply_markup=None) -> bool:
        """Отправляет текст любой длины; повторяется только несданная часть."""
        chunks = split_message(message)
        for index, chunk in enumerate(chunks):
            markup = reply_markup if index == len(chunks) - 1 else None
            if not await self._send_chunk(user_id, chunk, markup):
                return False
        return True

    async def _send_chunk(self, chat_id: int, text: str, reply_markup) -> bool:
        for _attempt in (1, 2):
            try:
                await self.bot.send_message(chat_id, text, reply_markup=reply_markup)
                return True
            except TelegramRetryAfter as exc:
                wait = min(exc.retry_after, 30)
                logger.info("Лимит Telegram: жду %s с и повторяю", wait)
                await asyncio.sleep(wait + 0.2)
            except TelegramNetworkError as exc:
                logger.warning("Сетевая ошибка при отправке %s: %s", chat_id, exc)
                await asyncio.sleep(1.0)
            except TelegramAPIError as exc:
                logger.warning("Не смог написать %s: %s", chat_id, exc)
                return False
        return False

    async def notify_many(self, user_ids: Sequence[int], message: str) -> int:
        sent = 0
        for user_id in user_ids:
            if await self.notify(user_id, message):
                sent += 1
            await asyncio.sleep(0.04)
        return sent
