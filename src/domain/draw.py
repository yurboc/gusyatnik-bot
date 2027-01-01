"""Жеребьёвка: чистая логика без Telegram и БД.

Правила:
    * каждый участник дарит ровно одному и получает ровно от одного;
    * никто не дарит сам себе;
    * запрещённые пары (exclusions) не дают друг другу.

Стратегия: сначала до `attempts` случайных перестановок (равномерно среди
допустимых), затем — точный поиск совершенного паросочетания в двудольном
графе «даритель → получатель» (алгоритм Куна). Он гарантированно находит
перестановку, если она существует, и честно сообщает, кого именно
ограничивают запреты.
"""

from __future__ import annotations

import random
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from const.limits import MAX_PARTICIPANTS, MIN_PARTICIPANTS


class DrawError(Exception):
    """Жеребьёвка невозможна."""


class NotEnoughParticipants(DrawError):
    def __init__(self, count: int, minimum: int = MIN_PARTICIPANTS):
        self.count = count
        self.minimum = minimum
        super().__init__(f"участников {count}, нужно минимум {minimum}")


class TooManyParticipants(DrawError):
    def __init__(self, count: int, maximum: int = MAX_PARTICIPANTS):
        self.count = count
        self.maximum = maximum
        super().__init__(f"участников {count}, максимум {maximum}")


class UnsolvableDraw(DrawError):
    def __init__(self, blocked: Sequence[int], reason: str = ""):
        self.blocked = list(blocked)
        super().__init__(reason or f"нет допустимых получателей у {self.blocked}")


class DrawAlreadyDone(DrawError):
    """Жеребьёвка уже проведена — повторная запись пар запрещена."""


def normalize_exclusions(exclusions: Iterable[Iterable[int]]) -> Set[frozenset]:
    return {frozenset(pair) for pair in exclusions if len(set(pair)) == 2}


def build_edges(ids: Sequence[int], exclusions: Set[frozenset]) -> Dict[int, Set[int]]:
    ids = list(ids)
    allowed = set(ids)
    return {
        giver: {
            receiver
            for receiver in allowed
            if receiver != giver and frozenset((giver, receiver)) not in exclusions
        }
        for giver in ids
    }


def validate_pairs(
    pairs: Sequence[Tuple[int, int]],
    ids: Sequence[int],
    exclusions: Iterable[Iterable[int]] = (),
) -> None:
    """Проверяет, что пары образуют допустимую перестановку. Бросает DrawError."""
    ids = list(ids)
    banned = normalize_exclusions(exclusions)
    givers = [giver for giver, _ in pairs]
    receivers = [receiver for _, receiver in pairs]

    if len(pairs) != len(ids):
        raise DrawError("число пар не совпадает с числом участников")
    if sorted(givers) != sorted(ids):
        raise DrawError("каждый должен дарить ровно один раз")
    if sorted(receivers) != sorted(ids):
        raise DrawError("каждый должен получать ровно один раз")

    for giver, receiver in pairs:
        if giver == receiver:
            raise DrawError(f"участник {giver} дарит сам себе")
        if frozenset((giver, receiver)) in banned:
            raise DrawError(f"запрещённая пара {giver} → {receiver}")


def _maximum_matching(
    ids: List[int], edges: Dict[int, Sequence[int]]
) -> Tuple[Dict[int, int], List[int]]:
    """Максимальное паросочетание (алгоритм Куна).

    Возвращает словарь «получатель → даритель» и список дарителей без пары.
    """
    match_right: Dict[int, int] = {}
    unmatched: List[int] = []

    def augment(giver: int, seen: Set[int]) -> bool:
        for receiver in edges[giver]:
            if receiver in seen:
                continue
            seen.add(receiver)
            owner = match_right.get(receiver)
            if owner is None or augment(owner, seen):
                match_right[receiver] = giver
                return True
        return False

    for giver in ids:
        if not augment(giver, set()):
            unmatched.append(giver)
    return match_right, unmatched


def blocked_participants(
    ids: Iterable[int], exclusions: Iterable[Iterable[int]] = ()
) -> List[int]:
    """Кого именно ограничивают запреты: без вариантов или без пары в мэтчинге."""
    ids = list(ids)
    banned = normalize_exclusions(exclusions)
    edges = build_edges(ids, banned)
    no_options = sorted(node for node in ids if not edges[node])
    _, unmatched = _maximum_matching(ids, edges)
    return sorted(set(no_options) | set(unmatched))


def draw_pairs(
    ids: Iterable[int],
    exclusions: Iterable[Iterable[int]] = (),
    rng: Optional[random.Random] = None,
    attempts: int = 300,
) -> List[Tuple[int, int]]:
    """Возвращает список пар (даритель, получатель) или бросает DrawError."""
    ids = list(ids)
    if len(set(ids)) != len(ids):
        raise DrawError("в списке участников есть дубликаты")
    if len(ids) < MIN_PARTICIPANTS:
        raise NotEnoughParticipants(len(ids))
    if len(ids) > MAX_PARTICIPANTS:
        raise TooManyParticipants(len(ids))

    rng = rng or random.Random()
    banned = normalize_exclusions(exclusions)
    edges = build_edges(ids, banned)

    # Быстрый путь: случайные перестановки дают равномерный выбор.
    for _ in range(attempts):
        receivers = list(ids)
        rng.shuffle(receivers)
        if all(receiver in edges[giver] for giver, receiver in zip(ids, receivers)):
            pairs = list(zip(ids, receivers))
            validate_pairs(pairs, ids, banned)
            return pairs

    # Точный путь: совершенное паросочетание найдётся, если оно существует.
    shuffled_edges = {giver: sorted(edges[giver]) for giver in ids}
    for giver in ids:
        rng.shuffle(shuffled_edges[giver])
    match_right, unmatched = _maximum_matching(ids, shuffled_edges)
    if unmatched:
        blocked = blocked_participants(ids, banned)
        raise UnsolvableDraw(
            blocked or sorted(unmatched),
            "допустимой перестановки не существует",
        )

    pairs = sorted((giver, receiver) for receiver, giver in match_right.items())
    validate_pairs(pairs, ids, banned)
    return pairs
