"""Уведомления всем участникам об изменении состава игры."""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Set, Tuple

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
    """После входа/выхода участника рассылает всем актуальный список.

    Пока рассылка по игре идёт, новые изменения копятся и уходят следующей
    одной пачкой: всплеск входов не превращается в n отдельных рассылок.
    """

    def __init__(self, repo: GameRepository, delivery: DeliveryService):
        self.repo = repo
        self.delivery = delivery
        self._pending: Dict[int, List[Tuple[str, Optional[int]]]] = {}
        self._busy: Set[int] = set()

    async def announce(
        self,
        game_id: int,
        event: str,
        skip_user_id: Optional[int] = None,
    ) -> int:
        self._pending.setdefault(game_id, []).append((event, skip_user_id))
        if game_id in self._busy:
            return 0
        self._busy.add(game_id)
        sent = 0
        try:
            while self._pending.get(game_id):
                sent += await self._broadcast(game_id, self._pending.pop(game_id))
        finally:
            self._busy.discard(game_id)
        return sent

    async def _broadcast(
        self, game_id: int, changes: List[Tuple[str, Optional[int]]]
    ) -> int:
        game = await self.repo.get_game(game_id)
        if game is None:
            return 0
        participants = await self.repo.list_participants(game_id)
        if len(participants) < 2:
            return 0
        body = T.ROSTER_CHANGED.format(
            title=T.e(game.title),
            event="\n".join(T.e(event) for event, _ in changes),
            count=len(participants),
            list=roster_lines(participants),
        )
        # Автора пропускаем, только если в пачке лишь его собственное изменение.
        skip_user_id = changes[0][1] if len(changes) == 1 else None
        targets = [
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
