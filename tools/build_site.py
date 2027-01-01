"""Собирает docs/changelog.html из CHANGELOG.md.

Без внешних зависимостей: поддерживает ровно тот Markdown, который есть
в CHANGELOG (заголовки, списки, ссылки, `код`, **жирный**). Запускается
и локально, и шагом в GitHub Actions, чтобы страница не отставала от файла.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
OUT = ROOT / "docs" / "changelog.html"
VERSION = ROOT / "src" / "version.py"
CHANGELOG_URL = "https://github.com/yurboc/gusyatnik-bot/blob/main/CHANGELOG.md"

INLINE = [
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\*\*([^*]+)\*\*"), r"<b>\1</b>"),
    (re.compile(r"\[([^\]]+)\]\(([^)]+)\)"), r'<a href="\2">\1</a>'),
]


def inline(text: str) -> str:
    out = html.escape(text, quote=False)
    for pattern, repl in INLINE:
        out = pattern.sub(repl, out)
    return out


def slug(text: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", text.lower(), flags=re.UNICODE)
    return re.sub(r"[\s]+", "-", clean).strip("-")


def convert(markdown: str) -> str:
    lines = markdown.splitlines()
    out: list[str] = []
    list_open = False
    para: list[str] = []
    used: dict[str, int] = {}

    def unique_id(text: str) -> str:
        base = slug(text)
        used[base] = used.get(base, 0) + 1
        return base if used[base] == 1 else f"{base}-{used[base]}"

    def flush_para() -> None:
        if para:
            out.append("<p>" + " ".join(inline(x) for x in para) + "</p>")
            para.clear()

    def close_list() -> None:
        nonlocal list_open
        if list_open:
            out.append("</ul>")
            list_open = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("### "):
            flush_para()
            close_list()
            text = stripped[4:]
            out.append(f'<h3 id="{unique_id(text)}">{inline(text)}</h3>')
        elif stripped.startswith("## "):
            flush_para()
            close_list()
            text = stripped[3:]
            out.append(f'<h2 id="{unique_id(text)}">{inline(text)}</h2>')
        elif stripped.startswith("# "):
            flush_para()
            close_list()
            out.append(f"<h1>{inline(stripped[2:])}</h1>")
        elif stripped.startswith("- "):
            flush_para()
            if not list_open:
                out.append("<ul>")
                list_open = True
            out.append("<li>" + inline(stripped[2:]) + "</li>")
        elif line.startswith("  ") and list_open and stripped:
            out[-1] = out[-1][:-5] + " " + inline(stripped) + "</li>"
        elif not stripped:
            flush_para()
            close_list()
        else:
            close_list()
            para.append(stripped)
    flush_para()
    close_list()
    return "\n".join(out)


def main() -> None:
    version = "0.0.0"
    match = re.search(r'__version__\s*=\s*"([^"]+)"', VERSION.read_text())
    if match:
        version = match.group(1)

    text = CHANGELOG.read_text()
    # Заголовок «Changelog» и строку про формат даёт сама страница,
    # поэтому берём содержимое начиная с первого релиза.
    start = text.find("\n## ")
    if start != -1:
        text = text[start + 1 :]
    body = convert(text)
    OUT.write_text(
        f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Гусятник — история версий</title>
<style>
  :root {{
    --bg: #0b2622;
    --card: #123832;
    --ink: #f4eee2;
    --muted: #a8c3bc;
    --accent: #f0853a;
    --line: #1f4a43;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(1200px 600px at 20% -10%, #17453d 0%, var(--bg) 60%);
    color: var(--ink);
    font: 16px/1.65 -apple-system, "Segoe UI", Roboto, Ubuntu, sans-serif;
  }}
  main {{ max-width: 760px; margin: 0 auto; padding: 56px 20px 80px; }}
  h1 {{ margin: 0 0 8px; font-size: 34px; letter-spacing: -0.02em; }}
  h2 {{ margin: 40px 0 12px; font-size: 22px; }}
  h3 {{ margin: 22px 0 8px; font-size: 16px; color: var(--muted);
        text-transform: uppercase; letter-spacing: .06em; }}
  ul {{ margin: 8px 0 8px 20px; padding: 0; }}
  li {{ margin: 6px 0; }}
  p {{ margin: 10px 0; color: var(--muted); }}
  code {{ background: #0a201c; border: 1px solid var(--line); border-radius: 6px;
          padding: 1px 6px; font-size: 14px; }}
  a {{ color: var(--accent); }}
  footer {{ margin-top: 48px; color: var(--muted); font-size: 14px; }}
</style>
</head>
<body>
<main>
  <h1>История версий</h1>
  <p>Формат — Keep a Changelog, версии — SemVer. Источник:
  <a href="{CHANGELOG_URL}">CHANGELOG.md</a>.</p>
{body}
  <footer>
    <a href="./">← На главную</a> · Гусятник {version}
  </footer>
</main>
</body>
</html>
""",
        encoding="utf-8",
    )
    print(f"docs/changelog.html: {OUT.stat().st_size} байт, версия {version}")


if __name__ == "__main__":
    main()
