"""Разовая миграция 2.1: убирает legacy-колонки и события снятых функций.

Что делает:
1. Пересобирает таблицу participants без received_at/revealed_at
   (SQLite 3.34 не умеет DROP COLUMN), сохраняя id и все остальные данные.
2. Удаляет из events записи kind='received' и kind='reveal' — историю
   снятых в 2.0 функций. Полная копия базы до миграции лежит в backups/.
3. Прогоняет foreign_key_check и quick_check.

Запускать только при остановленном боте. Скрипт идемпотентен: если колонок
уже нет, он ничего не меняет.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "gusyatnik.db"

PARTICIPANTS_NEW = """
CREATE TABLE participants_new (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id      INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL,
    username     TEXT,
    display_name TEXT    NOT NULL,
    wishes       TEXT,
    about        TEXT,
    joined_at    TEXT    NOT NULL,
    UNIQUE (game_id, user_id)
)
"""


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def bot_running() -> bool:
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", "gusyatnik-bot"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.stdout.strip() == "active"


def main() -> int:
    if not DB.exists():
        print(f"нет базы: {DB}")
        return 1
    if bot_running() and "--force" not in sys.argv:
        print("бот запущен — останови его или передай --force")
        return 1

    conn = sqlite3.connect(DB)
    conn.isolation_level = None
    conn.execute("PRAGMA foreign_keys = OFF")

    cols = columns(conn, "participants")
    has_legacy = {"received_at", "revealed_at"} <= cols
    if not has_legacy:
        print("колонок уже нет — миграция не нужна")
        return 0

    before = conn.execute("SELECT COUNT(*) FROM participants").fetchone()[0]
    legacy_events = conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind IN ('received', 'reveal')"
    ).fetchone()[0]
    print(f"участников до: {before}, legacy-событий: {legacy_events}")

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(PARTICIPANTS_NEW)
        conn.execute(
            "INSERT INTO participants_new "
            "(id, game_id, user_id, username, display_name, wishes, about, joined_at) "
            "SELECT id, game_id, user_id, username, display_name, wishes, about, "
            "joined_at FROM participants"
        )
        conn.execute("DROP TABLE participants")
        conn.execute("ALTER TABLE participants_new RENAME TO participants")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_participants_game "
            "ON participants (game_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_participants_user "
            "ON participants (user_id)"
        )
        conn.execute("DELETE FROM events WHERE kind IN ('received', 'reveal')")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    after = conn.execute("SELECT COUNT(*) FROM participants").fetchone()[0]
    left = columns(conn, "participants")
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
    orphans = conn.execute(
        "SELECT COUNT(*) FROM pairs p "
        "LEFT JOIN participants g ON g.id = p.giver_id "
        "LEFT JOIN participants r ON r.id = p.receiver_id "
        "WHERE g.id IS NULL OR r.id IS NULL"
    ).fetchone()[0]

    print(f"участников после: {after}, колонки: {sorted(left)}")
    print(f"foreign_key_check: {len(fk)} нарушений, сирот в pairs: {orphans}")
    print(f"quick_check: {integrity}")

    conn.execute("VACUUM")
    conn.close()
    return 0 if after == before and not fk and orphans == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
