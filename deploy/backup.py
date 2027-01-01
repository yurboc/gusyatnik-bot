"""Онлайн-бэкап SQLite без CLI sqlite3.

Использует sqlite3.Connection.backup: копия снимается согласованно даже при
работающем боте (WAL), в отличие от обычного cp.

    python3 deploy/backup.py [--keep 14] [--db data/gusyatnik.db]
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def rotate(dest: Path, keep: int) -> list[Path]:
    backups = sorted(dest.glob("gusyatnik-*.db"), reverse=True)
    removed = []
    for old in backups[keep:]:
        old.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            Path(str(old) + suffix).unlink(missing_ok=True)
        removed.append(old)
    return removed


def default_db() -> Path:
    """DB_PATH из .env или окружения; по умолчанию data/gusyatnik.db."""
    raw = os.getenv("DB_PATH")
    if not raw:
        env = BASE / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DB_PATH="):
                    raw = line.split("=", 1)[1].strip().strip('"')
                    break
    path = Path(raw) if raw else Path("data/gusyatnik.db")
    return path if path.is_absolute() else BASE / path


def make_backup(db_path: Path, dest: Path, keep: int) -> Path:
    if not dest.exists() or dest == BASE / "backups":
        dest.mkdir(parents=True, exist_ok=True)
        dest.chmod(0o700)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    target = dest / f"gusyatnik-{stamp}.db"

    # Файл создаётся сразу закрытым: в копии пары, пожелания и переписка.
    target.touch(mode=0o600, exist_ok=True)
    target.chmod(0o600)

    source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()

    check = sqlite3.connect(target)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        target.unlink(missing_ok=True)
        raise RuntimeError(f"битая копия: {result}")

    rotate(dest, keep)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Бэкап базы «Гусятника»")
    parser.add_argument("--db", default=str(default_db()))
    parser.add_argument("--dest", default=str(BASE / "backups"))
    parser.add_argument("--keep", type=int, default=14)
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"нет базы {db_path} — бэкапить нечего")
        return 0

    try:
        target = make_backup(db_path, Path(args.dest), args.keep)
    except RuntimeError as exc:
        print(f"{datetime.now():%F %T} backup FAILED: {exc}")
        return 1
    for suffix in ("-wal", "-shm"):
        Path(str(target) + suffix).unlink(missing_ok=True)
    size = target.stat().st_size / 1024
    print(f"{datetime.now():%F %T} backup: {target} ({size:.0f} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
