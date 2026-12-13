"""Доставка заданий: экранирование, отказ, лимит Telegram."""

from zoneinfo import ZoneInfo

import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage

from domain.models import Game, Participant
from services.delivery_service import DeliveryService, task_text

TZ = ZoneInfo("Europe/Moscow")


def make_game():
    from datetime import datetime, timezone

    return Game(
        id=1,
        chat_id=-100,
        title="Тест",
        status="drawn",
        budget="1500",
        event_at=datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc),
        reg_deadline=None,
        invite_code="CODE2345",
        created_by=1,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def make_participant(pid, user_id, name, username=None, wishes=None):
    from datetime import datetime, timezone

    return Participant(
        id=pid,
        game_id=1,
        user_id=user_id,
        username=username,
        display_name=name,
        wishes=wishes,
        about=None,
        joined_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


class StubBot:
    def __init__(self, errors=None):
        self.errors = list(errors or [])
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        if self.errors:
            error = self.errors.pop(0)
            if isinstance(error, Exception):
                raise error
        self.sent.append((chat_id, text))
        return None


def forbidden():
    return TelegramForbiddenError(
        method=SendMessage(chat_id=1, text="x"), message="bot was blocked"
    )


def retry_after(seconds):
    return TelegramRetryAfter(
        method=SendMessage(chat_id=1, text="x"),
        message="Too Many Requests",
        retry_after=seconds,
    )


def test_task_text_escapes_user_content():
    game = make_game()
    receiver = make_participant(2, 22, "Аня <b>", "anya", wishes="термос & носки")
    text = task_text(game, receiver, TZ)
    assert "&lt;b&gt;" in text
    assert "&amp;" in text
    assert "1500" in text


async def test_delivery_marks_blocked_users():
    giver = make_participant(1, 11, "Боря")
    receiver = make_participant(2, 22, "Аня")
    bot = StubBot([forbidden()])
    report = await DeliveryService(bot, TZ).send_tasks(make_game(), [(giver, receiver)])
    assert report.delivered == 0
    assert report.failed == [giver]


async def test_delivery_retries_on_rate_limit():
    giver = make_participant(1, 11, "Боря")
    receiver = make_participant(2, 22, "Аня")
    bot = StubBot([retry_after(0)])
    report = await DeliveryService(bot, TZ).send_tasks(make_game(), [(giver, receiver)])
    assert report.delivered == 1
    assert report.failed == []
    assert len(bot.sent) == 1


async def test_delivery_gives_up_after_second_rate_limit():
    giver = make_participant(1, 11, "Боря")
    receiver = make_participant(2, 22, "Аня")
    bot = StubBot([retry_after(0), retry_after(0)])
    report = await DeliveryService(bot, TZ).send_tasks(make_game(), [(giver, receiver)])
    assert report.delivered == 0
    assert report.failed == [giver]


@pytest.mark.parametrize("interval,expected", [(0.6, True)])
def test_throttle_allows_first_and_blocks_second(interval, expected):
    from middleware.throttle import ThrottleMiddleware

    throttle = ThrottleMiddleware(interval=interval)
    assert throttle.allow(1, now=100.0) is expected
    assert throttle.allow(1, now=100.1) is False
    assert throttle.allow(1, now=100.7) is True
    assert throttle.allow(2, now=100.71) is True
