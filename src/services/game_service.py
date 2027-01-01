"""Бизнес-логика игры: регистрация, пожелания, жеребьёвка."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

from const.limits import MAX_PARTICIPANTS, MIN_PARTICIPANTS, STATUS_REGISTRATION
from db.database import Database
from db.repositories import GameRepository
from domain.draw import (
    DrawAlreadyDone,
    DrawError,
    NotEnoughParticipants,
    UnsolvableDraw,
    draw_pairs,
)
from domain.models import (
    Game,
    Participant,
    make_rng,
    new_invite_code,
    utcnow,
)

logger = logging.getLogger(__name__)


class JoinStatus(str, Enum):
    OK = "ok"
    ALREADY = "already"
    CLOSED = "closed"
    NOT_FOUND = "not_found"
    FULL = "full"


@dataclass
class JoinResult:
    status: JoinStatus
    game: Optional[Game] = None
    participant: Optional[Participant] = None
    count: int = 0


@dataclass
class DrawResult:
    game: Game
    pairs: List[Tuple[Participant, Participant]] = field(default_factory=list)


class GameService:
    def __init__(self, db: Database):
        self.repo = GameRepository(db)

    async def create_game(
        self,
        chat_id: int,
        title: str,
        created_by: int,
        budget: Optional[str] = None,
        event_at=None,
        reg_deadline=None,
    ) -> Game:
        code = new_invite_code()
        while await self.repo.game_by_invite(code) is not None:
            code = new_invite_code()
        game = await self.repo.create_game(
            chat_id=chat_id,
            title=title,
            created_by=created_by,
            invite_code=code,
            budget=budget,
            event_at=event_at,
            reg_deadline=reg_deadline,
        )
        await self.repo.record_event("game_created", game.id)
        return game

    async def join(
        self,
        code: str,
        user_id: int,
        display_name: str,
        username: Optional[str] = None,
    ) -> JoinResult:
        game = await self.repo.game_by_invite(code)
        if game is None:
            return JoinResult(JoinStatus.NOT_FOUND)
        return await self.join_game(game, user_id, display_name, username)

    async def join_game(
        self,
        game: Game,
        user_id: int,
        display_name: str,
        username: Optional[str] = None,
    ) -> JoinResult:
        if not game.is_registration:
            return JoinResult(JoinStatus.CLOSED, game=game)
        if game.reg_deadline and game.reg_deadline < utcnow():
            return JoinResult(JoinStatus.CLOSED, game=game)

        status = await self.repo.join_atomic(
            game.id, user_id, display_name, username, MAX_PARTICIPANTS
        )
        count = await self.repo.count_participants(game.id)
        if status == "closed":
            return JoinResult(JoinStatus.CLOSED, game=game)
        if status == "full":
            return JoinResult(JoinStatus.FULL, game=game, count=count)
        participant = await self.repo.get_participant(game.id, user_id)
        if status == "already":
            await self.repo.touch_participant(game.id, user_id, display_name, username)
            return JoinResult(
                JoinStatus.ALREADY, game=game, participant=participant, count=count
            )
        await self.repo.record_event("participant_joined", game.id)
        return JoinResult(
            JoinStatus.OK, game=game, participant=participant, count=count
        )

    async def leave(self, game: Game, user_id: int) -> bool:
        if not game.is_registration:
            return False
        return await self.repo.leave_atomic(game.id, user_id)

    async def draw(self, game_id: int, seed: Optional[str] = None) -> DrawResult:
        game = await self.repo.get_game(game_id)
        if game is None:
            raise DrawError("игра не найдена")
        if not game.is_registration:
            raise DrawAlreadyDone("жеребьёвка уже проводилась")

        participants = await self.repo.list_participants(game_id)
        if len(participants) < MIN_PARTICIPANTS:
            raise NotEnoughParticipants(len(participants))
        by_id = {p.id: p for p in participants}

        def compute(ids, exclusions):
            rng = make_rng(seed)
            return draw_pairs(ids, exclusions, rng=rng, attempts=300)

        pairs = await self.repo.draw_atomic(game_id, compute, STATUS_REGISTRATION)
        await self.repo.record_event("draw_done", game_id)
        logger.info("Жеребьёвка игры %s: %s пар", game_id, len(pairs))
        return DrawResult(
            game=game,
            pairs=[(by_id[giver], by_id[receiver]) for giver, receiver in pairs],
        )

    async def reset_draw(self, game_id: int) -> None:
        await self.repo.clear_pairs(game_id)

    async def unsolvable_report(self, game_id: int) -> List[str]:
        """Человеческие имена участников без допустимых получателей."""
        participants = await self.repo.list_participants(game_id)
        exclusions = await self.repo.list_exclusions(game_id)
        try:
            draw_pairs([p.id for p in participants], exclusions)
        except UnsolvableDraw as exc:
            by_id = {p.id: p for p in participants}
            return [by_id[pid].display_name for pid in exc.blocked if pid in by_id]
        return []
