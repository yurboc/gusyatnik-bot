"""Онлайн-бэкап SQLite без CLI sqlite3.

Использует sqlite3.Connection.backup: копия снимается согласованно даже при
работающем боте (WAL), в отличие от обычного cp.

    python3 deploy/backup.py [--keep 14] [--db data/gusyatnik.db]
"""

from __future__ import annotations

import argparse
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
        removed.append(old)
    return removed


def make_backup(db_path: Path, dest: Path, keep: int) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    target = dest / f"gusyatnik-{stamp}.db"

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
    parser.add_argument("--db", default=str(BASE / "data" / "gusyatnik.db"))
    parser.add_argument("--dest", default=str(BASE / "backups"))
    parser.add_argument("--keep", type=int, default=14)
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"нет базы {db_path} — бэкапить нечего")
        return 0

    target = make_backup(db_path, Path(args.dest), args.keep)
    size = target.stat().st_size / 1024
    print(f"{datetime.now():%F %T} backup: {target} ({size:.0f} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
