"""Новые сценарии: состав участников, несколько игр, purge, догоняющие напоминания."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from const.limits import STATUS_DRAWN
from db.repositories import GameRepository
from domain.models import utcnow
from handlers.game import split_payload
from services.game_service import GameService
from services.reminder_service import ReminderService
from services.roster_service import RosterService

TZ = ZoneInfo("Europe/Moscow")


class FakeDelivery:
    def __init__(self):
        self.sent = []

    async def notify(self, user_id, message, reply_markup=None):
        self.sent.append((user_id, message))
        return True

    async def notify_many(self, user_ids, message):
        for user_id in user_ids:
            await self.notify(user_id, message)
        return len(list(user_ids))


async def make_game_with_players(db, count=2):
    service = GameService(db)
    game = await service.create_game(
        chat_id=-100777, title="Походный гусятник", created_by=1
    )
    for index in range(count):
        await service.join(game.invite_code, 101 + index, f"Участник {index}")
    return await service.repo.get_game(game.id)


def test_split_payload():
    assert split_payload("#3 привет") == (3, "привет")
    assert split_payload("#3") == (3, "")
    assert split_payload("просто текст") == (None, "просто текст")
    assert split_payload("#abc текст") == (None, "#abc текст")
    assert split_payload("") == (None, "")


async def test_roster_announce_sends_full_list(db):
    game = await make_game_with_players(db, count=2)
    delivery = FakeDelivery()
    roster = RosterService(GameRepository(db), delivery)

    sent = await roster.announce(
        game.id, "Прибавился новый участник: Боря.", skip_user_id=102
    )
    assert sent == 1
    user_id, message = delivery.sent[0]
    assert user_id == 101
    assert "1. Участник 0" in message
    assert "2. Участник 1" in message
    assert "Сейчас в игре 2 участников" in message


async def test_roster_skips_single_participant(db):
    game = await make_game_with_players(db, count=1)
    delivery = FakeDelivery()
    roster = RosterService(GameRepository(db), delivery)
    assert await roster.announce(game.id, "вошёл кто-то", skip_user_id=101) == 0
    assert delivery.sent == []


async def test_events_and_stats(db):
    service = GameService(db)
    game = await make_game_with_players(db, count=3)
    await service.draw(game.id)
    stats = await service.repo.stats()
    assert stats["draws"] == 1
    assert stats["joined"] == 3
    assert stats["participants"] == 3
    assert stats["games"]["drawn"] == 1


async def test_purge_removes_game_and_children(db):
    service = GameService(db)
    game = await make_game_with_players(db, count=3)
    await service.repo.set_status(game.id, STATUS_DRAWN)
    await service.repo.add_message(
        game.id,
        (await service.repo.get_participant(game.id, 101)).id,
        (await service.repo.get_participant(game.id, 102)).id,
        "привет",
    )
    await service.repo.delete_game(game.id)
    assert await service.repo.get_game(game.id) is None
    for table in ("participants", "pairs", "exclusions", "anon_messages", "reminders"):
        row = await db.fetch_one(
            f"SELECT COUNT(*) AS n FROM {table} WHERE game_id = ?", (game.id,)
        )
        assert row["n"] == 0, table


async def test_reminder_catches_up_after_downtime(db):
    service = GameService(db)
    game = await make_game_with_players(db, count=2)
    await service.repo.set_status(game.id, STATUS_DRAWN)
    past = utcnow() - timedelta(hours=2)
    await db.execute(
        "UPDATE games SET event_at = ? WHERE id = ?", (past.isoformat(), game.id)
    )

    delivery = FakeDelivery()
    reminders = ReminderService(None, GameRepository(db), delivery, TZ)
    await reminders.tick()
    assert len(delivery.sent) == 2

    await reminders.tick()
    assert len(delivery.sent) == 2


async def test_deadline_passed_notifies_organizer(db):
    game = await make_game_with_players(db, count=2)
    past = utcnow() - timedelta(hours=1)
    await db.execute(
        "UPDATE games SET reg_deadline = ? WHERE id = ?", (past.isoformat(), game.id)
    )

    delivery = FakeDelivery()
    reminders = ReminderService(None, GameRepository(db), delivery, TZ)
    await reminders.tick()

    organizer_messages = [text for uid, text in delivery.sent if uid == game.created_by]
    assert organizer_messages
    assert "минимум 3" in organizer_messages[0]

    await reminders.tick()
    again = [text for uid, text in delivery.sent if uid == game.created_by]
    assert len(again) == 1
