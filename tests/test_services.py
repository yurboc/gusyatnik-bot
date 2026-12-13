"""Сервисы: регистрация, жеребьёвка, экспорт, напоминания."""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from const.limits import STATUS_DRAWN
from db.repositories import GameRepository
from domain.draw import DrawAlreadyDone
from domain.models import utcnow
from services.export_service import build_csv, build_csv_bytes
from services.game_service import GameService, JoinStatus
from services.reminder_service import ReminderService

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


async def seed_game(service, count=3):
    game = await service.create_game(
        chat_id=-100500, title="Гусятник", created_by=1, budget="1000"
    )
    for index in range(count):
        await service.join(game.invite_code, 100 + index, f"Участник {index}")
    return await service.repo.get_game(game.id)


async def test_join_flow(db):
    service = GameService(db)
    game = await seed_game(service, count=0)

    first = await service.join(game.invite_code.lower(), 1, "Аня", "anya")
    assert first.status is JoinStatus.OK
    assert first.count == 1

    again = await service.join(game.invite_code, 1, "Аня", "anya")
    assert again.status is JoinStatus.ALREADY

    missing = await service.join("NOSUCHCD", 2, "Боря")
    assert missing.status is JoinStatus.NOT_FOUND


async def test_join_closed_after_draw(db):
    service = GameService(db)
    game = await seed_game(service, count=3)
    await service.draw(game.id)
    result = await service.join(game.invite_code, 999, "Опоздавший")
    assert result.status is JoinStatus.CLOSED


async def test_draw_and_reset(db):
    service = GameService(db)
    game = await seed_game(service, count=4)
    result = await service.draw(game.id, seed="fixed")
    assert len(result.pairs) == 4
    pairs = [(g.id, r.id) for g, r in result.pairs]
    assert sorted(g for g, _ in pairs) == sorted(r for _, r in pairs)
    assert all(g != r for g, r in pairs)

    stored = await service.repo.get_game(game.id)
    assert stored.status == STATUS_DRAWN
    assert len(await service.repo.list_pairs(game.id)) == 4

    with pytest.raises(DrawAlreadyDone):
        await service.draw(game.id)

    await service.reset_draw(game.id)
    assert (await service.repo.get_game(game.id)).is_registration


async def test_draw_respects_exclusions(db):
    service = GameService(db)
    game = await seed_game(service, count=4)
    participants = await service.repo.list_participants(game.id)
    await service.repo.add_exclusion(game.id, participants[0].id, participants[1].id)
    result = await service.draw(game.id, seed="excl")
    ids = {g.id: r.id for g, r in result.pairs}
    assert ids[participants[0].id] != participants[1].id
    assert ids[participants[1].id] != participants[0].id


async def test_leave(db):
    service = GameService(db)
    game = await seed_game(service, count=0)
    await service.join(game.invite_code, 5, "Аня")
    reloaded = await service.repo.get_game(game.id)
    assert await service.leave(reloaded, 5) is True
    assert await service.repo.count_participants(game.id) == 0
    assert await service.leave(reloaded, 5) is False


async def test_export_csv(db):
    service = GameService(db)
    game = await seed_game(service, count=3)
    participants = await service.repo.list_participants(game.id)
    await service.repo.update_profile(
        participants[0].id, wishes="термос; большой", about="горы"
    )
    await service.draw(game.id, seed="csv")
    await service.repo.set_received(participants[0].id)
    pairs = await service.repo.list_pairs(game.id)

    # По умолчанию — без распределения: только состав, пожелания и статусы.
    text = build_csv(game, await service.repo.list_participants(game.id))
    lines = text.strip().splitlines()
    assert lines[0].startswith("game_id;game;status")
    assert "gives_to" not in lines[0]
    assert len(lines) == 4

    import csv
    import io

    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    assert len(rows) == 3
    row = next(r for r in rows if r["wishes"] == "термос; большой")
    assert row["about"] == "горы"
    assert row["received"] == "да"
    assert "gives_to" not in row

    # Полный экспорт с парами — только по явному запросу.
    full = build_csv(game, participants, pairs, include_pairs=True)
    assert "gives_to" in full.splitlines()[0]
    full_rows = list(csv.DictReader(io.StringIO(full), delimiter=";"))
    assert all(r["gives_to"] for r in full_rows)

    payload = build_csv_bytes(game, participants, pairs, include_pairs=True)
    assert payload.startswith(b"\xef\xbb\xbf")
    assert payload.decode("utf-8-sig").startswith("game_id;")
    assert len(pairs) == 3


async def test_reminder_event(db):
    service = GameService(db)
    game = await seed_game(service, count=3)
    await service.draw(game.id)
    await service.repo.set_status(game.id, STATUS_DRAWN)
    refreshed = await service.repo.get_game(game.id)
    await db.execute(
        "UPDATE games SET event_at = ? WHERE id = ?",
        ((utcnow() + timedelta(hours=2)).isoformat(), game.id),
    )

    delivery = FakeDelivery()
    reminders = ReminderService(None, GameRepository(db), delivery, TZ)
    await reminders.tick()
    assert len(delivery.sent) == 3

    await reminders.tick()
    assert len(delivery.sent) == 3  # повторно не отправляем

    assert refreshed is not None


async def test_reminder_wishes(db):
    service = GameService(db)
    game = await seed_game(service, count=2)
    await db.execute(
        "UPDATE games SET reg_deadline = ? WHERE id = ?",
        ((utcnow() + timedelta(hours=1)).isoformat(), game.id),
    )
    participants = await service.repo.list_participants(game.id)
    await service.repo.update_profile(participants[0].id, wishes="термос")

    delivery = FakeDelivery()
    reminders = ReminderService(None, GameRepository(db), delivery, TZ)
    await reminders.tick()
    assert len(delivery.sent) == 1
    assert delivery.sent[0][0] == participants[1].user_id
