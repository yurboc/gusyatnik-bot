"""Разбиение длинных сообщений под лимит Telegram."""

from __future__ import annotations

from typing import List


def split_message(text: str, limit: int = 4000) -> List[str]:
    """Режет длинный текст на части по строкам (лимит Telegram — 4096)."""
    if len(text) <= limit:
        return [text]
    parts: List[str] = []
    current = ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 <= limit:
            current = f"{current}\n{line}" if current else line
        else:
            if current:
                parts.append(current)
            while len(line) > limit:
                parts.append(line[:limit])
                line = line[limit:]
            current = line
    if current:
        parts.append(current)
    return parts
