"""Подключение к SQLite и транзакции."""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Optional

import aiosqlite

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


class Database:
    """Одно соединение на процесс: бот однопоточный, WAL включён."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if self._conn is not None:
            return
        # Внутри пары, пожелания и переписка: доступ только владельцу.
        if not self.path.parent.exists():
            self.path.parent.mkdir(parents=True, mode=0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        with contextlib.suppress(OSError):
            self.path.chmod(0o600)
        conn = await aiosqlite.connect(self.path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA busy_timeout=5000")
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        await conn.executescript(schema)
        await conn.commit()
        self._conn = conn

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() не вызван")
        return self._conn

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def fetch_all(self, sql: str, params: tuple = ()) -> list:
        async with self.conn.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def fetch_one(self, sql: str, params: tuple = ()):
        async with self.conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def execute(self, sql: str, params: tuple = ()) -> int:
        """Выполняет запрос, возвращает число затронутых строк."""
        async with self._lock:
            cursor = await self.conn.execute(sql, params)
            await self.conn.commit()
            rowcount = cursor.rowcount
            await cursor.close()
        return rowcount

    async def insert(self, sql: str, params: tuple = ()) -> int:
        """Выполняет INSERT, возвращает lastrowid."""
        async with self._lock:
            cursor = await self.conn.execute(sql, params)
            await self.conn.commit()
            last_id = cursor.lastrowid
            await cursor.close()
        return int(last_id or 0)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Транзакция с немедленной блокировкой записи (BEGIN IMMEDIATE)."""
        async with self._lock:
            await self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                await self.conn.rollback()
                raise
            else:
                await self.conn.commit()
