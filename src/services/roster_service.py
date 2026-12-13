"""Уведомления всем участникам об изменении состава игры."""

from __future__ import annotations

import logging
from typing import List

from const import text as T
from db.repositories import GameRepository
from services.delivery_service import DeliveryService

logger = logging.getLogger(__name__)


def roster_lines(participants) -> str:
    return "\n".join(
        f"{number}. {T.e(person.display_name)}"
        for number, person in enumerate(participants, start=1)
    )


class RosterService:
    """После входа/выхода участника рассылает всем актуальный список."""

    def __init__(self, repo: GameRepository, delivery: DeliveryService):
        self.repo = repo
        self.delivery = delivery

    async def announce(
        self,
        game_id: int,
        event: str,
        skip_user_id: int | None = None,
    ) -> int:
        game = await self.repo.get_game(game_id)
        if game is None:
            return 0
        participants = await self.repo.list_participants(game_id)
        if len(participants) < 2:
            return 0
        body = T.ROSTER_CHANGED.format(
            title=T.e(game.title),
            event=T.e(event),
            count=len(participants),
            list=roster_lines(participants),
        )
        targets: List[int] = [
            person.user_id for person in participants if person.user_id != skip_user_id
        ]
        sent = await self.delivery.notify_many(targets, body)
        logger.info(
            "Состав игры %s изменился, уведомлено %s/%s",
            game_id,
            sent,
            len(targets),
        )
        return sent
