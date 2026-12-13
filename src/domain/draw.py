"""Жеребьёвка: чистая логика без Telegram и БД.

Правила:
    * каждый участник дарит ровно одному и получает ровно от одного;
    * никто не дарит сам себе;
    * запрещённые пары (exclusions) не дают друг другу.

Стратегия: до `attempts` случайных перестановок с проверкой (равномерно
среди допустимых), затем рандомизированный поиск гамильтонова цикла.
"""

from __future__ import annotations

import random
from collections import Counter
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


def _find_cycle(
    ids: List[int],
    edges: Dict[int, Set[int]],
    rng: random.Random,
    max_steps: int,
) -> Optional[List[int]]:
    """Ищет гамильтонов цикл в графе допустимых подарков (рандомизированно)."""
    start = ids[0]
    order_pos = {node: pos for pos, node in enumerate(ids)}
    path = [start]
    used = {start}
    steps = 0

    def dfs() -> bool:
        nonlocal steps
        steps += 1
        if steps > max_steps:
            return False
        current = path[-1]
        if len(path) == len(ids):
            return start in edges[current]
        candidates = [n for n in edges[current] if n not in used]
        # Сначала те, у кого меньше свободных вариантов — так поиск не тонет.
        rng.shuffle(candidates)
        candidates.sort(key=lambda node: len(edges[node] - used))
        for node in candidates:
            if node == start:
                continue
            path.append(node)
            used.add(node)
            if dfs():
                return True
            path.pop()
            used.discard(node)
        return False

    del order_pos
    if not dfs():
        return None
    return list(path)


def draw_pairs(
    ids: Iterable[int],
    exclusions: Iterable[Iterable[int]] = (),
    rng: Optional[random.Random] = None,
    attempts: int = 300,
    max_steps: int = 100_000,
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

    out_degree = Counter({node: len(edges[node]) for node in ids})
    in_degree = Counter()
    for node in ids:
        for receiver in edges[node]:
            in_degree[receiver] += 1

    blocked = sorted(
        {node for node in ids if out_degree[node] == 0 or in_degree[node] == 0}
    )
    if blocked:
        raise UnsolvableDraw(blocked)

    for _ in range(attempts):
        receivers = list(ids)
        rng.shuffle(receivers)
        if all(receiver in edges[giver] for giver, receiver in zip(ids, receivers)):
            pairs = list(zip(ids, receivers))
            validate_pairs(pairs, ids, banned)
            return pairs

    cycle = _find_cycle(ids, edges, rng, max_steps)
    if cycle is None:
        # Диагностика: у кого меньше всего вариантов.
        tight = sorted(ids, key=lambda node: out_degree[node])[:5]
        raise UnsolvableDraw(tight, "допустимой перестановки не существует")

    pairs = [(cycle[i], cycle[(i + 1) % len(cycle)]) for i in range(len(cycle))]
    validate_pairs(pairs, ids, banned)
    return pairs
