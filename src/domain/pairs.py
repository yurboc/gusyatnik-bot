"""Форматирование пар «кто кому дарит» для сообщений организатору."""

from __future__ import annotations

from typing import List, Sequence

from const import text as T
from domain.models import Pair, Participant


def pairs_lines(
    participants: Sequence[Participant],
    pairs: Sequence[Pair],
    mention: bool = True,
) -> List[str]:
    by_id = {p.id: p for p in participants}
    lines: List[str] = []
    for pair in pairs:
        giver = by_id.get(pair.giver_id)
        receiver = by_id.get(pair.receiver_id)
        if not giver or not receiver:
            continue
        left = giver.mention if mention else T.e(giver.display_name)
        right = receiver.mention if mention else T.e(receiver.display_name)
        lines.append(f"{left} → {right}")
    return lines
