"""Свойства жеребьёвки: биекция, отсутствие самоподарков, запреты."""

import random

import pytest

from domain.draw import (
    DrawError,
    NotEnoughParticipants,
    UnsolvableDraw,
    blocked_participants,
    build_edges,
    draw_pairs,
    validate_pairs,
)


def check_properties(pairs, ids, exclusions=()):
    assert sorted(g for g, _ in pairs) == sorted(ids)
    assert sorted(r for _, r in pairs) == sorted(ids)
    banned = {frozenset(pair) for pair in exclusions}
    for giver, receiver in pairs:
        assert giver != receiver
        assert frozenset((giver, receiver)) not in banned


def test_basic_bijection():
    pairs = draw_pairs([1, 2, 3, 4, 5], rng=random.Random(1))
    check_properties(pairs, [1, 2, 3, 4, 5])


def test_three_participants():
    pairs = draw_pairs([10, 20, 30], rng=random.Random(7))
    check_properties(pairs, [10, 20, 30])


def test_too_few_raises():
    with pytest.raises(NotEnoughParticipants):
        draw_pairs([1, 2])


def test_duplicates_rejected():
    with pytest.raises(DrawError):
        draw_pairs([1, 1, 2, 3])


def test_exclusions_respected():
    ids = [1, 2, 3, 4, 5, 6]
    exclusions = [(1, 2), (3, 4), (5, 6)]
    for seed in range(30):
        pairs = draw_pairs(ids, exclusions, rng=random.Random(seed))
        check_properties(pairs, ids, exclusions)


def test_unsolvable_configuration():
    ids = [1, 2, 3]
    exclusions = [(1, 2), (1, 3), (2, 1), (2, 3)]
    with pytest.raises(UnsolvableDraw):
        draw_pairs(ids, exclusions)


def test_one_participant_blocked():
    ids = [1, 2, 3, 4]
    exclusions = [(1, 2), (1, 3), (1, 4)]
    with pytest.raises(UnsolvableDraw) as exc:
        draw_pairs(ids, exclusions)
    assert 1 in exc.value.blocked


def test_seed_is_reproducible():
    first = draw_pairs([1, 2, 3, 4, 5, 6], rng=random.Random("seed"))
    second = draw_pairs([1, 2, 3, 4, 5, 6], rng=random.Random("seed"))
    assert first == second


def test_rejection_path_falls_back_to_cycle():
    # Полный запрет обратных рёбер: допустим только один цикл.
    ids = [1, 2, 3, 4, 5]
    exclusions = [
        (1, 2),
        (2, 1),
        (2, 3),
        (3, 2),
        (3, 4),
        (4, 3),
        (4, 5),
        (5, 4),
        (5, 1),
        (1, 5),
    ]
    pairs = draw_pairs(ids, exclusions, rng=random.Random(3))
    check_properties(pairs, ids, exclusions)


def test_large_group_is_fast():
    ids = list(range(1, 201))
    pairs = draw_pairs(ids, rng=random.Random(11))
    check_properties(pairs, ids)


def test_validate_catches_self_gift():
    with pytest.raises(DrawError):
        validate_pairs([(1, 1), (2, 3), (3, 2)], [1, 2, 3])


def test_validate_catches_banned_pair():
    with pytest.raises(DrawError):
        validate_pairs([(1, 2), (2, 3), (3, 1)], [1, 2, 3], [(1, 2)])


def test_build_edges_symmetry():
    edges = build_edges([1, 2, 3], {frozenset((1, 2))})
    assert 3 in edges[1]
    assert 2 not in edges[1]
    assert 1 not in edges[2]
    assert 1 not in edges[1]


def test_matching_path_finds_solution_with_attempts_zero():
    # 1↔2 и 3↔4 запрещены: допустимо только 1,2 → 3,4 и 3,4 → 1,2.
    ids = [1, 2, 3, 4]
    exclusions = [(1, 2), (3, 4)]
    pairs = draw_pairs(ids, exclusions, rng=random.Random(1), attempts=0)
    check_properties(pairs, ids, exclusions)
    assert {frozenset(pair) for pair in pairs} == {
        frozenset((1, 3)),
        frozenset((2, 4)),
    }


def test_matching_path_on_two_groups():
    ids = list(range(1, 7))
    exclusions = [(1, 2), (3, 4), (5, 6)]
    pairs = draw_pairs(ids, exclusions, rng=random.Random(7), attempts=0)
    check_properties(pairs, ids, exclusions)
    assert len(pairs) == 6


def test_blocked_participants_deterministic():
    ids = [1, 2, 3, 4]
    exclusions = [(1, 2), (1, 3), (1, 4)]
    blocked = blocked_participants(ids, exclusions)
    assert blocked == [1]
    assert blocked_participants(ids, exclusions) == blocked


def test_large_group_matching_is_fast(capsys=None):
    import time

    ids = list(range(200))
    exclusions = [(i, i + 1) for i in range(0, 198, 2)]
    start = time.monotonic()
    pairs = draw_pairs(ids, exclusions, rng=random.Random(42), attempts=0)
    elapsed = time.monotonic() - start
    check_properties(pairs, ids, exclusions)
    assert elapsed < 10.0, f"жеребьёвка 200 участников заняла {elapsed:.1f} с"
