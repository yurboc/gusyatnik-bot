"""Проверки исправлений по аудиту: разбор аргументов, даты, экранирование."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from domain.models import parse_user_datetime
from handlers.helpers import split_game_arg, split_message

TZ = ZoneInfo("Europe/Moscow")


def test_split_game_arg_keeps_user_ids():
    assert split_game_arg("123456789 Иван") == (None, "123456789 Иван")
    assert split_game_arg("#3 123456789 Иван") == (3, "123456789 Иван")
    assert split_game_arg("#3") == (3, "")
    assert split_game_arg("@a @b") == (None, "@a @b")
    assert split_game_arg("") == (None, "")


def test_split_message_respects_limit():
    text = "\n".join(f"строка {i}" for i in range(500))
    parts = split_message(text, limit=200)
    assert len(parts) > 1
    assert all(len(part) <= 200 for part in parts)
    assert "\n".join(parts).count("строка") == 500


def test_parse_datetime_29_february():
    parsed = parse_user_datetime("29.02", TZ)
    assert parsed is not None
    assert parsed.day == 29 and parsed.month == 2
    assert parsed.year >= datetime.now(timezone.utc).year
    assert parsed > datetime.now(timezone.utc)


def test_parse_datetime_rejects_past():
    assert parse_user_datetime("20.12.2020", TZ) is None


def test_parse_datetime_deadline_end_of_day():
    event = parse_user_datetime("25.12", TZ)
    deadline = parse_user_datetime("25.12", TZ, end_of_day=True)
    assert event.hour == 9  # 12:00 MSK = 09:00 UTC
    assert deadline.hour == 20  # 23:59 MSK = 20:59 UTC
    assert deadline > event


def test_pairs_lines_escape_names():
    from domain.models import Pair, Participant
    from domain.pairs import pairs_lines

    giver = Participant(
        id=1,
        game_id=1,
        user_id=1,
        username=None,
        display_name="Аня <3",
        wishes=None,
        about=None,
        joined_at=datetime.now(timezone.utc),
    )
    receiver = Participant(
        id=2,
        game_id=1,
        user_id=2,
        username="nick",
        display_name="Боря",
        wishes=None,
        about=None,
        joined_at=datetime.now(timezone.utc),
    )
    lines = pairs_lines([giver, receiver], [Pair(1, 1, 2)], mention=False)
    assert "&lt;3" in lines[0]
