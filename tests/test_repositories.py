"""Репозитории на временной БД."""

import pytest

from db.repositories import GameRepository


async def make_game(repo):
    return await repo.create_game(
        chat_id=-100123,
        title="Тестовый гусятник",
        created_by=1,
        invite_code="ABCD2345",
        budget="1500",
    )


async def add(repo, game_id, user_id, name, username=None):
    status = await repo.join_atomic(game_id, user_id, name, username, 200)
    return await repo.get_participant(game_id, user_id), status == "ok"


async def save(repo, game_id, pairs):
    await repo.draw_atomic(game_id, lambda ids, exclusions: pairs, "registration")


async def test_create_and_fetch_game(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    assert game.id > 0
    assert game.is_registration
    fetched = await repo.get_game(game.id)
    assert fetched.title == game.title
    assert fetched.budget == "1500"
    assert (await repo.game_by_invite("abcd2345")).id == game.id


async def test_join_is_idempotent(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    first, created = await add(repo, game.id, 10, "Аня", "anya")
    second, created_again = await add(repo, game.id, 10, "Аня", "anya")
    assert created is True
    assert created_again is False
    assert first.id == second.id
    assert await repo.count_participants(game.id) == 1


async def test_profile_updates(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    participant, _ = await add(repo, game.id, 10, "Аня")
    await repo.update_profile(participant.id, wishes="термос", about="люблю горы")
    updated = await repo.get_participant(game.id, 10)
    assert updated.wishes == "термос"
    assert updated.about == "люблю горы"


async def test_exclusions(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    a, _ = await add(repo, game.id, 10, "Аня")
    b, _ = await add(repo, game.id, 11, "Боря")
    assert await repo.add_exclusion(game.id, a.id, b.id) is True
    assert await repo.add_exclusion(game.id, a.id, b.id) is False
    assert await repo.list_exclusions(game.id) == [(a.id, b.id)]
    assert await repo.remove_exclusion(game.id, b.id, a.id) == 1
    assert await repo.list_exclusions(game.id) == []


async def test_save_and_clear_pairs(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    a, _ = await add(repo, game.id, 10, "Аня")
    b, _ = await add(repo, game.id, 11, "Боря")
    c, _ = await add(repo, game.id, 12, "Вова")
    await save(repo, game.id, [(a.id, b.id), (b.id, c.id), (c.id, a.id)])
    reloaded = await repo.get_game(game.id)
    assert reloaded.is_drawn
    assert len(await repo.list_pairs(game.id)) == 3
    assert (await repo.pair_by_giver(game.id, a.id)).receiver_id == b.id
    assert (await repo.pair_by_receiver(game.id, a.id)).giver_id == c.id

    await repo.clear_pairs(game.id)
    reloaded = await repo.get_game(game.id)
    assert reloaded.is_registration
    assert await repo.list_pairs(game.id) == []


async def test_save_pairs_requires_status(db):
    from domain.draw import DrawAlreadyDone

    repo = GameRepository(db)
    game = await make_game(repo)
    a, _ = await add(repo, game.id, 10, "Аня")
    b, _ = await add(repo, game.id, 11, "Боря")
    c, _ = await add(repo, game.id, 12, "Вова")
    await save(repo, game.id, [(a.id, b.id), (b.id, c.id), (c.id, a.id)])
    with pytest.raises(DrawAlreadyDone):
        await save(repo, game.id, [(a.id, c.id), (c.id, b.id), (b.id, a.id)])


async def test_find_participant(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    participant, _ = await add(repo, game.id, 555, "Аня", "anya")
    assert (await repo.find_participant(game.id, "@anya")).id == participant.id
    assert (await repo.find_participant(game.id, "555")).id == participant.id
    assert await repo.find_participant(game.id, "ghost") is None


async def test_messages_and_reminders(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    a, _ = await add(repo, game.id, 10, "Аня")
    b, _ = await add(repo, game.id, 11, "Боря")
    await repo.add_message(game.id, a.id, b.id, "привет")
    assert await repo.count_messages(game.id, a.id, b.id) == 1
    assert await repo.count_messages(game.id, b.id, a.id) == 0

    assert await repo.reminder_sent(game.id, "event_24h") is False
    await repo.mark_reminder(game.id, "event_24h")
    assert await repo.reminder_sent(game.id, "event_24h") is True


async def test_participants_without_wishes(db):
    repo = GameRepository(db)
    game = await make_game(repo)
    a, _ = await add(repo, game.id, 10, "Аня")
    b, _ = await add(repo, game.id, 11, "Боря")
    await repo.update_profile(a.id, wishes="термос", about="горы")
    missing = await repo.participants_without_wishes(game.id)
    assert [p.id for p in missing] == [b.id]


async def test_prune_fsm_states(db):
    from datetime import datetime, timezone

    await db.execute(
        "INSERT INTO fsm_states (key, state, data, updated_at) "
        "VALUES ('bot:1:1:1:', 'Wishes:wishes', '{}', '2020-01-01T00:00:00+00:00')"
    )
    await db.execute(
        "INSERT INTO fsm_states (key, state, data, updated_at) "
        "VALUES ('bot:1:2:2:', 'Wishes:wishes', '{}', ?)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    removed = await GameRepository(db).prune_fsm_states(days=30)
    assert removed == 1
    rows = await db.fetch_all("SELECT key FROM fsm_states")
    assert [row["key"] for row in rows] == ["bot:1:2:2:"]
