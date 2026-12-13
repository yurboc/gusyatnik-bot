"""Экспорт игры в CSV (Excel-совместимый: UTF-8 BOM, разделитель «;»)."""

from __future__ import annotations

import csv
import io
from typing import Dict, List, Sequence

from domain.models import Game, Pair, Participant, status_label

HEADER = [
    "game_id",
    "game",
    "status",
    "n",
    "name",
    "username",
    "telegram_id",
    "wishes",
    "about",
    "gives_to",
    "gives_to_username",
    "received",
    "revealed",
]


def build_csv(
    game: Game,
    participants: Sequence[Participant],
    pairs: Sequence[Pair],
) -> str:
    by_id: Dict[int, Participant] = {p.id: p for p in participants}
    giver_to_receiver = {pair.giver_id: pair.receiver_id for pair in pairs}
    receiver_to_giver = {pair.receiver_id: pair.giver_id for pair in pairs}

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(HEADER)

    for number, person in enumerate(participants, start=1):
        receiver = by_id.get(giver_to_receiver.get(person.id, -1))
        giver = by_id.get(receiver_to_giver.get(person.id, -1))
        writer.writerow(
            [
                game.id,
                game.title,
                status_label(game.status),
                number,
                person.display_name,
                f"@{person.username}" if person.username else "",
                person.user_id,
                person.wishes or "",
                person.about or "",
                receiver.display_name if receiver else "",
                f"@{receiver.username}" if receiver and receiver.username else "",
                "да" if person.received_at else "нет",
                "да" if giver and giver.revealed_at else "нет",
            ]
        )
    return buffer.getvalue()


def build_csv_bytes(
    game: Game,
    participants: Sequence[Participant],
    pairs: Sequence[Pair],
) -> bytes:
    return ("\ufeff" + build_csv(game, participants, pairs)).encode("utf-8")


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
        left = giver.mention if mention else giver.display_name
        right = receiver.mention if mention else receiver.display_name
        lines.append(f"{left} → {right}")
    return lines
