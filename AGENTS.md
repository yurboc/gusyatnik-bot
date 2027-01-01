# AGENTS.md — gusyatnik-bot

Инструкции для агентов и людей, которые будут менять этот репозиторий.

## Что это

Telegram-бот «гусятник» (тайный Санта для турклуба): aiogram 3 + SQLite,
один процесс, long polling. Источник истины по поведению — `docs/spec.md`;
архитектурные решения — `docs/architecture.md` и `docs/decisions.md`.

## Запуск

Все пути конфигурации и БД считаются от корня репозитория (`BASE_DIR` в
`src/config.py`), но запускать нужно из `src/`:

```bash
cd src && python -u bot_main.py
cd src && python bot_main.py --check   # проверка конфига и схемы без polling
```

## Проверки перед коммитом

```bash
source venv312/bin/activate   # или venv/, если в нём Python 3.11+
black --check src tests deploy tools
flake8 src tests deploy tools        # .flake8: 88, E203/E701
pytest                  # 84 теста, сеть не нужна
```

## Конвенции

- Слои: `handlers` → `services` → `db/repositories` → SQLite. SQL только в
  `db/repositories.py`; в хендлерах — только вызовы сервисов/репозиториев.
- Все пользовательские тексты — в `src/const/text.py`; в хендлерах строк нет.
  Пользовательский ввод экранируется `T.e()` перед HTML-разметкой.
- Ограничения (длины, минимум участников) — в `src/const/limits.py`.
- FSM-состояния — классы в `src/const/states.py`; хранилище —
  `src/fsm/sqlite_storage.py` (данные в таблице `fsm_states`).
- Хендлеры с диалогами фильтруются `dialog_input`, чтобы команды вроде `/draw`
  не съедались как текст ответа.
- Права: `created_by` игры или `ADMIN_IDS` из `.env`; проверка в
  `handlers/helpers.is_admin`, а не в каждом хендлере.
- Даты: храним ISO UTC, показываем в `TIMEZONE`; разбор ввода —
  `domain.models.parse_user_datetime`.
- Жеребьёвка: только `domain.draw.draw_pairs` (перестановка с отбраковкой +
  поиск паросочетания), затем `validate_pairs`.
- Коммиты: `feat:`, `fix:`, `docs:`, `test:`, `chore:`; тело — по-русски,
  трейлер `Co-authored-by: Hermes Agent <hermes@localhost>`.
- Антифлуд (`middleware/throttle.py`) стоит **только** на callback_query:
  лимит на текстовые сообщения может съесть пожелания и ответы диалога.
- Рассылка заданий идёт с паузой 0.04 с и повтором на `TelegramRetryAfter`:
  при 200 участниках иначе ловим 429 и теряем часть заданий.
- Пользовательские тексты бота в мессенджере (имя, описания) меняются
  `deploy/setup_bot.py`, аватарка — только через @BotFather: Bot API её не умеет.
- Версия — только `src/version.py`; поднимать её вместе с `CHANGELOG.md` и тегом `vX.Y.Z`.
- Статистика — таблица `events` (`repo.record_event`), только агрегаты и никаких
  персональных данных; `/stats` не отдаётся организаторам игры.
- Бэкап БД — `deploy/backup.py` (sqlite3.backup + integrity_check, без CLI);
  cron ставится пользовательский, не системный. Второй сервер —
  в `deploy/backup.env` (вне git).
- `requirements.txt` — только рантайм; pytest/black/flake8 живут в
  `requirements-dev.txt`. В Docker ставится первый файл.
- Docker: `Dockerfile` (python:3.12-slim, non-root UID 10001) и compose с
  bind-mount `./data`. После правок схемы или env проверяй
  `docker compose run --rm bot python bot_main.py --check`.

## Ловушки

- `.env` содержит токен — не коммитить; `.gitignore` уже исключает `.env`,
  `data/`, `*.db`, `venv/`.
- `bot_main.py --check` создаёт `data/gusyatnik.db` — это нормально, файл
  игнорируется git.
- Глобальные `Router`-объекты подключаются к диспетчеру один раз: в тестах
  нельзя строить два диспетчера в одном процессе (поэтому сквозной тест один).
- SQLite: один процесс, WAL; не открывать второе соединение на запись.
- `black`/`flake8` запускать только с путём (`src tests`), иначе они полезут
  в `venv/`.
