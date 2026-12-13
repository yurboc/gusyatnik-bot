"""Middleware: прокидывает зависимости в хендлеры."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from config import Settings
from db.database import Database
from db.repositories import GameRepository
from services.delivery_service import DeliveryService
from services.game_service import GameService
from services.roster_service import RosterService


class AppMiddleware(BaseMiddleware):
    def __init__(
        self,
        db: Database,
        settings: Settings,
        service: GameService,
        repo: GameRepository,
        delivery: DeliveryService,
        roster: RosterService,
    ):
        self.db = db
        self.settings = settings
        self.service = service
        self.repo = repo
        self.delivery = delivery
        self.roster = roster

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        data["db"] = self.db
        data["settings"] = self.settings
        data["service"] = self.service
        data["repo"] = self.repo
        data["delivery"] = self.delivery
        data["roster"] = self.roster
        return await handler(event, data)
