"""Репозитории: весь SQL живёт здесь."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from typing import List, Optional, Sequence, Tuple

from const.limits import ACTIVE_STATUSES, STATUS_DRAWN, STATUS_REGISTRATION
from db.database import Database
from domain.draw import DrawAlreadyDone
from domain.models import (
    AnonMessage,
    Game,
    Pair,
    Participant,
    from_iso,
    to_iso,
    utcnow,
)


class GameRepository:
    def __init__(self, db: Database):
        self.db = db

    # --- игры ---
    async def create_game(
        self,
        chat_id: int,
        title: str,
        created_by: int,
        invite_code: str,
        budget: Optional[str] = None,
        event_at=None,
        reg_deadline=None,
    ) -> Game:
        now = to_iso(utcnow())
        game_id = await self.db.insert(
            """
            INSERT INTO games (chat_id, title, status, budget, event_at,
                               reg_deadline, invite_code, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chat_id,
                title,
                STATUS_REGISTRATION,
                budget,
                to_iso(event_at),
                to_iso(reg_deadline),
                invite_code,
                created_by,
                now,
            ),
        )
        game = await self.get_game(game_id)
        assert game is not None
        return game

    async def get_game(self, game_id: int) -> Optional[Game]:
        row = await self.db.fetch_one("SELECT * FROM games WHERE id = ?", (game_id,))
        return Game.from_row(row) if row else None

    async def game_by_invite(self, code: str) -> Optional[Game]:
        row = await self.db.fetch_one(
            "SELECT * FROM games WHERE invite_code = ?", (code.upper(),)
        )
        return Game.from_row(row) if row else None

    async def active_game_in_chat(self, chat_id: int) -> Optional[Game]:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        row = await self.db.fetch_one(
            f"SELECT * FROM games WHERE chat_id = ? AND status IN ({placeholders}) "
            "ORDER BY id DESC LIMIT 1",
            (chat_id, *ACTIVE_STATUSES),
        )
        return Game.from_row(row) if row else None

    async def active_games_of_admin(self, user_id: int) -> List[Game]:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        rows = await self.db.fetch_all(
            f"SELECT * FROM games WHERE created_by = ? AND status IN ({placeholders}) "
            "ORDER BY id DESC",
            (user_id, *ACTIVE_STATUSES),
        )
        return [Game.from_row(row) for row in rows]

    async def last_game_of_admin(self, user_id: int) -> Optional[Game]:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        row = await self.db.fetch_one(
            f"SELECT * FROM games WHERE created_by = ? AND status IN ({placeholders}) "
            "ORDER BY id DESC LIMIT 1",
            (user_id, *ACTIVE_STATUSES),
        )
        if row:
            return Game.from_row(row)
        row = await self.db.fetch_one(
            "SELECT * FROM games WHERE created_by = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        )
        return Game.from_row(row) if row else None

    async def list_games_for_user(self, user_id: int) -> List[Game]:
        rows = await self.db.fetch_all(
            """
            SELECT g.* FROM games g
            JOIN participants p ON p.game_id = g.id
            WHERE p.user_id = ?
            ORDER BY g.id DESC
            """,
            (user_id,),
        )
        return [Game.from_row(row) for row in rows]

    async def list_games_by_status(self, *statuses: str) -> List[Game]:
        placeholders = ",".join("?" for _ in statuses)
        rows = await self.db.fetch_all(
            f"SELECT * FROM games WHERE status IN ({placeholders}) ORDER BY id",
            tuple(statuses),
        )
        return [Game.from_row(row) for row in rows]

    async def set_status(self, game_id: int, status: str) -> None:
        await self.db.execute(
            "UPDATE games SET status = ? WHERE id = ?", (status, game_id)
        )

    async def delete_game(self, game_id: int) -> None:
        """Удаляет игру; участники, пары, запреты и сообщения уходят каскадом."""
        await self.db.execute("DELETE FROM games WHERE id = ?", (game_id,))

    async def set_invite_message(self, game_id: int, message_id: int) -> None:
        await self.db.execute(
            "UPDATE games SET invite_message_id = ? WHERE id = ?", (message_id, game_id)
        )

    async def save_pairs(
        self,
        game_id: int,
        pairs: Sequence[Tuple[int, int]],
        seed: Optional[str] = None,
        require_status: Optional[str] = None,
    ) -> None:
        """Атомарно записывает пары и переводит игру в drawn.

        `require_status` защищает от двойной жеребьёвки: если статус успел
        измениться (второй админ нажал /draw), транзакция откатывается.
        """
        drawn_at = to_iso(utcnow())
        async with self.db.transaction() as conn:
            if require_status is not None:
                cursor = await conn.execute(
                    "SELECT status FROM games WHERE id = ?", (game_id,)
                )
                row = await cursor.fetchone()
                await cursor.close()
                if row is None or row["status"] != require_status:
                    raise DrawAlreadyDone("жеребьёвка уже проведена")
            await conn.execute("DELETE FROM pairs WHERE game_id = ?", (game_id,))
            await conn.executemany(
                "INSERT INTO pairs (game_id, giver_id, receiver_id) VALUES (?, ?, ?)",
                [(game_id, giver, receiver) for giver, receiver in pairs],
            )
            await conn.execute(
                "UPDATE games SET status = ?, drawn_at = ?, draw_seed = ? WHERE id = ?",
                (STATUS_DRAWN, drawn_at, seed, game_id),
            )

    async def clear_pairs(self, game_id: int) -> None:
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM pairs WHERE game_id = ?", (game_id,))
            await conn.execute(
                "UPDATE games SET status = ?, drawn_at = NULL, draw_seed = NULL, "
                "reg_deadline = NULL WHERE id = ?",
                (STATUS_REGISTRATION, game_id),
            )

    async def list_pairs(self, game_id: int) -> List[Pair]:
        rows = await self.db.fetch_all(
            "SELECT * FROM pairs WHERE game_id = ? ORDER BY giver_id", (game_id,)
        )
        return [Pair.from_row(row) for row in rows]

    async def pair_by_giver(self, game_id: int, participant_id: int) -> Optional[Pair]:
        row = await self.db.fetch_one(
            "SELECT * FROM pairs WHERE game_id = ? AND giver_id = ?",
            (game_id, participant_id),
        )
        return Pair.from_row(row) if row else None

    async def pair_by_receiver(
        self, game_id: int, participant_id: int
    ) -> Optional[Pair]:
        row = await self.db.fetch_one(
            "SELECT * FROM pairs WHERE game_id = ? AND receiver_id = ?",
            (game_id, participant_id),
        )
        return Pair.from_row(row) if row else None

    # --- участники ---
    async def add_participant(
        self,
        game_id: int,
        user_id: int,
        display_name: str,
        username: Optional[str] = None,
    ) -> Tuple[Participant, bool]:
        """Возвращает участника и признак «создан сейчас»."""
        existing = await self.get_participant(game_id, user_id)
        if existing:
            return existing, False
        await self.db.execute(
            """
            INSERT INTO participants (game_id, user_id, username, display_name,
                                      joined_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (game_id, user_id, username, display_name, to_iso(utcnow())),
        )
        created = await self.get_participant(game_id, user_id)
        assert created is not None
        return created, True

    async def join_atomic(
        self,
        game_id: int,
        user_id: int,
        display_name: str,
        username: Optional[str],
        max_participants: int,
    ) -> str:
        """Проверки статуса, дедлайна и лимита вместе со вставкой в одной транзакции."""
        now = to_iso(utcnow())
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT status, reg_deadline FROM games WHERE id = ?", (game_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None:
                return "not_found"
            if row["status"] != STATUS_REGISTRATION:
                return "closed"
            if row["reg_deadline"] and row["reg_deadline"] < now:
                return "closed"
            cursor = await conn.execute(
                "SELECT id FROM participants WHERE game_id = ? AND user_id = ?",
                (game_id, user_id),
            )
            existing = await cursor.fetchone()
            await cursor.close()
            if existing is not None:
                return "already"
            cursor = await conn.execute(
                "SELECT COUNT(*) AS n FROM participants WHERE game_id = ?",
                (game_id,),
            )
            count = int((await cursor.fetchone())["n"])
            await cursor.close()
            if count >= max_participants:
                return "full"
            await conn.execute(
                "INSERT INTO participants (game_id, user_id, username, display_name, "
                "joined_at) VALUES (?, ?, ?, ?, ?)",
                (game_id, user_id, username, display_name, now),
            )
            return "ok"

    async def leave_atomic(self, game_id: int, user_id: int) -> bool:
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT status FROM games WHERE id = ?", (game_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None or row["status"] != STATUS_REGISTRATION:
                return False
            cursor = await conn.execute(
                "DELETE FROM participants WHERE game_id = ? AND user_id = ?",
                (game_id, user_id),
            )
            return cursor.rowcount > 0

    async def draw_atomic(self, game_id: int, compute, require_status: str) -> list:
        """Читает состав и запреты, считает пары и пишет их в одной транзакции."""
        drawn_at = to_iso(utcnow())
        async with self.db.transaction() as conn:
            cursor = await conn.execute(
                "SELECT status FROM games WHERE id = ?", (game_id,)
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None or row["status"] != require_status:
                raise DrawAlreadyDone("жеребьёвка уже проведена")
            cursor = await conn.execute(
                "SELECT id FROM participants WHERE game_id = ? ORDER BY id", (game_id,)
            )
            ids = [int(r["id"]) for r in await cursor.fetchall()]
            await cursor.close()
            cursor = await conn.execute(
                "SELECT a_id, b_id FROM exclusions WHERE game_id = ?", (game_id,)
            )
            exclusions = [
                (int(r["a_id"]), int(r["b_id"])) for r in await cursor.fetchall()
            ]
            await cursor.close()
            pairs = compute(ids, exclusions)
            await conn.execute("DELETE FROM pairs WHERE game_id = ?", (game_id,))
            await conn.executemany(
                "INSERT INTO pairs (game_id, giver_id, receiver_id) VALUES (?, ?, ?)",
                [(game_id, giver, receiver) for giver, receiver in pairs],
            )
            await conn.execute(
                "UPDATE games SET status = ?, drawn_at = ?, draw_seed = NULL "
                "WHERE id = ?",
                (STATUS_DRAWN, drawn_at, game_id),
            )
        return pairs

    async def get_participant(
        self, game_id: int, user_id: int
    ) -> Optional[Participant]:
        row = await self.db.fetch_one(
            "SELECT * FROM participants WHERE game_id = ? AND user_id = ?",
            (game_id, user_id),
        )
        return Participant.from_row(row) if row else None

    async def get_participant_by_id(self, participant_id: int) -> Optional[Participant]:
        row = await self.db.fetch_one(
            "SELECT * FROM participants WHERE id = ?", (participant_id,)
        )
        return Participant.from_row(row) if row else None

    async def find_participant(
        self, game_id: int, needle: str
    ) -> Optional[Participant]:
        """Ищет по @username или user_id."""
        needle = (needle or "").strip().lstrip("@")
        if needle.isdigit():
            row = await self.db.fetch_one(
                "SELECT * FROM participants WHERE game_id = ? AND user_id = ?",
                (game_id, int(needle)),
            )
        else:
            row = await self.db.fetch_one(
                "SELECT * FROM participants WHERE game_id = ? AND "
                "LOWER(username) = LOWER(?)",
                (game_id, needle),
            )
        return Participant.from_row(row) if row else None

    async def list_participants(self, game_id: int) -> List[Participant]:
        rows = await self.db.fetch_all(
            "SELECT * FROM participants WHERE game_id = ? ORDER BY joined_at, id",
            (game_id,),
        )
        return [Participant.from_row(row) for row in rows]

    async def count_participants(self, game_id: int) -> int:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM participants WHERE game_id = ?", (game_id,)
        )
        return int(row["n"]) if row else 0

    async def participants_without_wishes(self, game_id: int) -> List[Participant]:
        rows = await self.db.fetch_all(
            "SELECT * FROM participants WHERE game_id = ? AND "
            "(wishes IS NULL OR TRIM(wishes) = '')",
            (game_id,),
        )
        return [Participant.from_row(row) for row in rows]

    async def update_profile(
        self,
        participant_id: int,
        wishes: Optional[str] = None,
        about: Optional[str] = None,
        replace: bool = False,
    ) -> None:
        if replace:
            await self.db.execute(
                "UPDATE participants SET wishes = ?, about = ? WHERE id = ?",
                (wishes, about, participant_id),
            )
        else:
            await self.db.execute(
                "UPDATE participants SET wishes = COALESCE(?, wishes), "
                "about = COALESCE(?, about) WHERE id = ?",
                (wishes, about, participant_id),
            )

    async def remove_participant(self, participant_id: int) -> None:
        await self.db.execute(
            "DELETE FROM participants WHERE id = ?", (participant_id,)
        )

    async def touch_participant(
        self,
        game_id: int,
        user_id: int,
        display_name: str,
        username: Optional[str],
    ) -> None:
        """Обновляет имя/username, не трогая пожелания."""
        await self.db.execute(
            "UPDATE participants SET display_name = ?, username = ? "
            "WHERE game_id = ? AND user_id = ?",
            (display_name, username, game_id, user_id),
        )

    # --- исключения ---
    async def add_exclusion(self, game_id: int, a_id: int, b_id: int) -> bool:
        try:
            await self.db.execute(
                "INSERT INTO exclusions (game_id, a_id, b_id) VALUES (?, ?, ?)",
                (game_id, a_id, b_id),
            )
        except sqlite3.IntegrityError:
            return False
        return True

    async def remove_exclusion(self, game_id: int, a_id: int, b_id: int) -> int:
        return await self.db.execute(
            "DELETE FROM exclusions WHERE game_id = ? AND "
            "((a_id = ? AND b_id = ?) OR (a_id = ? AND b_id = ?))",
            (game_id, a_id, b_id, b_id, a_id),
        )

    async def list_exclusions(self, game_id: int) -> List[Tuple[int, int]]:
        rows = await self.db.fetch_all(
            "SELECT a_id, b_id FROM exclusions WHERE game_id = ?", (game_id,)
        )
        return [(row["a_id"], row["b_id"]) for row in rows]

    # --- анонимные сообщения ---
    async def add_message(
        self, game_id: int, from_id: int, to_id: int, text: str
    ) -> None:
        await self.db.execute(
            "INSERT INTO anon_messages (game_id, from_id, to_id, text, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (game_id, from_id, to_id, text, to_iso(utcnow())),
        )

    async def count_messages(self, game_id: int, from_id: int, to_id: int) -> int:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM anon_messages "
            "WHERE game_id = ? AND from_id = ? AND to_id = ?",
            (game_id, from_id, to_id),
        )
        return int(row["n"]) if row else 0

    async def list_messages(self, game_id: int) -> List[AnonMessage]:
        rows = await self.db.fetch_all(
            "SELECT * FROM anon_messages WHERE game_id = ? ORDER BY id", (game_id,)
        )
        return [
            AnonMessage(
                id=row["id"],
                game_id=row["game_id"],
                from_id=row["from_id"],
                to_id=row["to_id"],
                text=row["text"],
                created_at=from_iso(row["created_at"]),
            )
            for row in rows
        ]

    # --- события и статистика ---
    async def record_event(
        self, kind: str, game_id: Optional[int] = None, value: int = 1
    ) -> None:
        await self.db.execute(
            "INSERT INTO events (kind, game_id, value, created_at) "
            "VALUES (?, ?, ?, ?)",
            (kind, game_id, value, to_iso(utcnow())),
        )

    async def sum_events(self, kind: str) -> int:
        row = await self.db.fetch_one(
            "SELECT COALESCE(SUM(value), 0) AS n FROM events WHERE kind = ?",
            (kind,),
        )
        return int(row["n"]) if row else 0

    async def stats(self) -> dict:
        games = {}
        for row in await self.db.fetch_all(
            "SELECT status, COUNT(*) AS n FROM games GROUP BY status"
        ):
            games[row["status"]] = int(row["n"])
        participants = await self.db.fetch_one("SELECT COUNT(*) AS n FROM participants")
        return {
            "games": games,
            "participants": int(participants["n"]),
            "draws": await self.sum_events("draw_done"),
            "failed": await self.sum_events("delivery_failed"),
            "joined": await self.sum_events("participant_joined"),
        }

    async def prune_fsm_states(self, days: int = 30) -> int:
        """Удаляет брошенные диалоги FSM старше N дней."""
        cutoff = to_iso(utcnow() - timedelta(days=days))
        return await self.db.execute(
            "DELETE FROM fsm_states WHERE updated_at < ?", (cutoff,)
        )

    # --- напоминания ---
    async def reminder_sent(self, game_id: int, kind: str) -> bool:
        row = await self.db.fetch_one(
            "SELECT 1 FROM reminders WHERE game_id = ? AND kind = ?", (game_id, kind)
        )
        return row is not None

    async def mark_reminder(self, game_id: int, kind: str) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO reminders (game_id, kind, sent_at) "
            "VALUES (?, ?, ?)",
            (game_id, kind, to_iso(utcnow())),
        )
