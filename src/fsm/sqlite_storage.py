"""FSM-хранилище в SQLite: диалоги переживают рестарт сервиса."""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StorageKey

from db.database import Database
from domain.models import to_iso, utcnow


class SQLiteStorage(BaseStorage):
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _key(key: StorageKey) -> str:
        thread = key.thread_id or 0
        return "|".join(
            str(part)
            for part in (
                key.bot_id,
                key.chat_id,
                key.user_id,
                thread,
                key.destiny,
                key.business_connection_id or "-",
            )
        )

    async def set_state(self, key: StorageKey, state=None) -> None:
        state_value = state.state if isinstance(state, State) else state
        storage_key = self._key(key)
        now = to_iso(utcnow())
        await self.db.execute(
            "INSERT OR IGNORE INTO fsm_states (key, state, data, updated_at) "
            "VALUES (?, ?, '{}', ?)",
            (storage_key, state_value, now),
        )
        await self.db.execute(
            "UPDATE fsm_states SET state = ?, updated_at = ? WHERE key = ?",
            (state_value, now, storage_key),
        )

    async def get_state(self, key: StorageKey) -> Optional[str]:
        row = await self.db.fetch_one(
            "SELECT state FROM fsm_states WHERE key = ?", (self._key(key),)
        )
        return row["state"] if row else None

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        payload = json.dumps(dict(data), ensure_ascii=False)
        storage_key = self._key(key)
        now = to_iso(utcnow())
        await self.db.execute(
            "INSERT OR IGNORE INTO fsm_states (key, state, data, updated_at) "
            "VALUES (?, NULL, ?, ?)",
            (storage_key, payload, now),
        )
        await self.db.execute(
            "UPDATE fsm_states SET data = ?, updated_at = ? WHERE key = ?",
            (payload, now, storage_key),
        )

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT data FROM fsm_states WHERE key = ?", (self._key(key),)
        )
        if not row or not row["data"]:
            return {}
        try:
            return json.loads(row["data"])
        except json.JSONDecodeError:
            return {}

    async def close(self) -> None:
        # Соединение принадлежит Database и закрывается при остановке приложения.
        return None
