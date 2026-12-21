"""Доменные модели и работа со временем."""

from __future__ import annotations

import random
import secrets
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Optional

from const.limits import (
    ACTIVE_STATUSES,
    INVITE_CODE_LEN,
    STATUS_CANCELLED,
    STATUS_DRAWN,
    STATUS_FINISHED,
    STATUS_REGISTRATION,
)

UTC = timezone.utc
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def utcnow() -> datetime:
    return datetime.now(tz=UTC)


def to_iso(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def from_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def new_invite_code(length: int = INVITE_CODE_LEN) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


DATE_FORMATS = (
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
    "%d.%m %H:%M",
    "%d.%m",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%m %H:%M",
    "%d/%m",
)


def parse_user_datetime(text: str, tz) -> Optional[datetime]:
    """Разбирает дату из сообщения пользователя. Возвращает aware datetime в UTC."""
    raw = (text or "").strip()
    if not raw:
        return None
    now = datetime.now(tz=tz)
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        has_time = "%H" in fmt
        if "%Y" not in fmt:
            parsed = parsed.replace(year=now.year)
            if parsed.replace(tzinfo=tz) < now - timedelta(days=30):
                parsed = parsed.replace(year=now.year + 1)
        parsed = parsed.replace(tzinfo=tz)
        if not has_time:
            parsed = datetime.combine(parsed.date(), time(hour=12), tzinfo=tz)
        return parsed.astimezone(UTC)
    return None


def format_datetime(value: Optional[datetime], tz) -> str:
    if value is None:
        return "—"
    local = value.astimezone(tz)
    return local.strftime("%d.%m.%Y %H:%M")


@dataclass
class Game:
    id: int
    chat_id: int
    title: str
    status: str
    budget: Optional[str]
    event_at: Optional[datetime]
    reg_deadline: Optional[datetime]
    invite_code: str
    created_by: int
    created_at: datetime
    drawn_at: Optional[datetime] = None
    draw_seed: Optional[str] = None
    invite_message_id: Optional[int] = None

    @classmethod
    def from_row(cls, row) -> "Game":
        return cls(
            id=row["id"],
            chat_id=row["chat_id"],
            title=row["title"],
            status=row["status"],
            budget=row["budget"],
            event_at=from_iso(row["event_at"]),
            reg_deadline=from_iso(row["reg_deadline"]),
            invite_code=row["invite_code"],
            created_by=row["created_by"],
            created_at=from_iso(row["created_at"]),
            drawn_at=from_iso(row["drawn_at"]),
            draw_seed=row["draw_seed"],
            invite_message_id=row["invite_message_id"],
        )

    @property
    def is_registration(self) -> bool:
        return self.status == STATUS_REGISTRATION

    @property
    def is_drawn(self) -> bool:
        return self.status == STATUS_DRAWN

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def has_chat(self) -> bool:
        """Игра привязана к группе, где бот состоит (chat_id=0 — игра из лички)."""
        return self.chat_id != 0


@dataclass
class Participant:
    id: int
    game_id: int
    user_id: int
    username: Optional[str]
    display_name: str
    wishes: Optional[str]
    about: Optional[str]
    joined_at: datetime
    # Legacy-колонки: остались в схеме ради старых баз, код их не использует.
    received_at: Optional[datetime] = None
    revealed_at: Optional[datetime] = None

    @classmethod
    def from_row(cls, row) -> "Participant":
        return cls(
            id=row["id"],
            game_id=row["game_id"],
            user_id=row["user_id"],
            username=row["username"],
            display_name=row["display_name"],
            wishes=row["wishes"],
            about=row["about"],
            joined_at=from_iso(row["joined_at"]),
            received_at=from_iso(row["received_at"]),
            revealed_at=from_iso(row["revealed_at"]),
        )

    @property
    def mention(self) -> str:
        if self.username:
            return f"@{self.username}"
        return f'<a href="tg://user?id={self.user_id}">{self.display_name}</a>'


@dataclass
class Pair:
    game_id: int
    giver_id: int
    receiver_id: int

    @classmethod
    def from_row(cls, row) -> "Pair":
        return cls(
            game_id=row["game_id"],
            giver_id=row["giver_id"],
            receiver_id=row["receiver_id"],
        )


@dataclass
class AnonMessage:
    id: int
    game_id: int
    from_id: int
    to_id: int
    text: str
    created_at: datetime


def make_rng(seed: Optional[str] = None) -> random.Random:
    return random.Random(seed)


def status_label(status: str) -> str:
    return {
        STATUS_REGISTRATION: "регистрация",
        STATUS_DRAWN: "жеребьёвка проведена",
        STATUS_FINISHED: "завершена",
        STATUS_CANCELLED: "отменена",
    }.get(status, status)
