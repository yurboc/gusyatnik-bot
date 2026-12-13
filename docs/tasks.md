# Задачи

Статусы: `[ ]` — не начата, `[~]` — в работе, `[x]` — готова и проверена.

## P0. Спека и каркас
- [x] T-01 `docs/spec.md` — требования, допущения, критерии приёмки
- [x] T-02 `docs/architecture.md` — компоненты, модель данных, сценарии, риски
- [x] T-03 `docs/plan.md` + `docs/tasks.md` + `docs/decisions.md`
- [x] T-04 Скелет репозитория, `.gitignore`, `.env.example`, `requirements.txt`

## P1. Каркас и данные (NFR-01,02,05,07; FR-24,25)
- [x] T-05 `src/config.py` — настройки из `.env`
- [x] T-06 `src/db/schema.sql` + `database.py` (aiosqlite, WAL, миграция схемы)
- [x] T-07 `src/db/repositories.py` — games/participants/pairs/exclusions/messages/reminders
- [x] T-08 `src/fsm/sqlite_storage.py` — FSM-состояния в БД
- [x] T-09 `src/bot_main.py`, `const/text.py`, `const/states.py`, `/start`, `/help`, `/cancel`

## P2. Игра и регистрация (FR-01…08)
- [x] T-10 `/newgame` — диалог создания игры в группе
- [x] T-11 deep-link `join_<code>`, `/join`, идемпотентность, запрет после жеребьёвки
- [x] T-12 `/wishes` — диалог пожеланий и «о себе», `/leave`, `/status`
- [x] T-13 `/add`, `/kick` — ручное управление составом

## P3. Жеребьёвка (FR-09…15)
- [x] T-14 `domain/draw.py` — перестановка с отбраковкой + поиск гамильтонова цикла
- [x] T-15 `/exclude`, `/unexclude`, `/exclusions`
- [x] T-16 `/draw` — проверки, транзакционная запись пар, `/resetdraw`
- [x] T-17 `DeliveryService` — приватная рассылка заданий и отчёт о недоставке

## P4. После жеребьёвки (FR-16…19)
- [x] T-18 `/ask` (получателю) и `/hint` (дарителю) — анонимная переписка с лимитом
- [x] T-19 `/received` + кнопка, уведомление дарителю
- [x] T-20 `/reveal` — раскрытие дарителя (благодарности убраны в v1.4)

## P5. Админ-функции (FR-21…23, 26)
- [x] T-21 `/export` — CSV (UTF-8 BOM, `;`), только админам
- [x] T-22 `/pairs`, `/publish`, `/close`, `/cancelgame`
- [x] T-23 throttle-middleware и проверка прав `admin_only`

## P6. Напоминания (FR-20)
- [x] T-24 `ReminderService` + таблица `reminders`, планировщик в процессе

## P7. Качество и деплой (NFR-03,04,06)
- [x] T-25 `tests/test_draw.py` — свойства, исключения, нерешаемые конфигурации
- [x] T-26 `tests/test_repositories.py`, `tests/test_services.py`
- [x] T-27 `black`, `flake8`, `.flake8`, `pyproject.toml`
- [x] T-28 `deploy/gusyatnik-bot.service`, `deploy/install.sh`, README, AGENTS.md

## v1.1 (сделано)
- [x] T-33 выбор игры при участии в нескольких (FR-28)
- [x] T-34 уведомления об изменении состава с полным списком (FR-27)
- [x] T-35 догоняющие напоминания и сигнал «дедлайн прошёл» (FR-29)
- [x] T-36 `/purge` — удаление завершённой игры (FR-30)
- [x] T-37 аватарка, тексты профиля, бэкап БД, антифлуд на кнопки
- [x] T-38 диаграмма архитектуры (archify)

## v1.2 (сделано)
- [x] T-39 Docker: Dockerfile, docker-compose.yml, .dockerignore, docs/deployment.md
- [x] T-40 бэкап без CLI sqlite3 (deploy/backup.py) + ежедневный cron в 04:00
- [x] T-41 требования разделены на runtime и dev

## v1.3 (сделано)
- [x] T-42 игра из лички без добавления бота в чат (FR-31)
- [x] T-43 по умолчанию скрыто распределение: /pairs и /export full — по подтверждению, /export без пар; /thanks убран

## Бэклог (не входит в v1.4)
См. `docs/backlog.md`: B-01…B-19 — от минимума участников до Prometheus и Sentry.

## После v1.0 (could)
- [ ] T-29 вишлист со ссылками на товары
- [ ] T-30 фото подарков в отчёте
- [ ] T-31 напоминания по часовому поясу клуба
- [ ] T-32 docker-compose вариант
