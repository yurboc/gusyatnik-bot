# Архитектура: Telegram-бот «Гусятник»

Версия 1.4.1. Интерактивная схема: [`architecture.html`](architecture.html)
(построена archify из этого описания). Сценарии: [`sequence-onboarding.html`](sequence-onboarding.html),
[`sequence-draw.html`](sequence-draw.html), [`sequence-anon.html`](sequence-anon.html),
[`sequence-delivery.html`](sequence-delivery.html), [`sequence-reminders.html`](sequence-reminders.html).

## 1. Обзор

Один процесс: aiogram 3 (long polling) → роутеры → сервисы (доменная логика) → репозитории → SQLite.
Никаких брокеров, кэшей и вебхуков. Всё состояние — в БД, включая FSM-диалоги, поэтому рестарт сервиса безопасен.

```
Telegram ──polling──► aiogram Dispatcher
                        ├── middlewares (db, user, throttling)
                        ├── routers
                        │    ├── common   /start /help /cancel /status
                        │    ├── registration  /join /wishes /leave
                        │    ├── game     /ask /hint /received /reveal
                        │    └── admin    /newgame /draw /export /pairs /publish /exclude ...
                        ├── services  GameService · DrawService · DeliveryService · ExportService
                        │             RosterService (рассылка «состав изменился»)
                        │             ReminderService (догоняющие напоминания)
                        └── storage   repositories → SQLite (WAL)
```

### 1.1. Почему так

| Решение | Альтернативы | Обоснование |
|---------|--------------|-------------|
| aiogram 3 + long polling | python-telegram-bot; webhook | Один VPS без домена/TLS; aiogram 3 уже используется в `virtual-camp`, знакомый стек |
| SQLite (WAL) | Postgres | 1 CPU / 1.8 ГБ, десятки участников; WAL даёт параллельные чтения, бэкап = копия файла |
| Слои handlers → services → repos | «толстые» хендлеры | Жеребьёвку и права надо тестировать без Telegram; сервисы — чистые функции + БД |
| FSM-состояния в SQLite | MemoryStorage, Redis | Рестарт не должен оставлять участника в «введите пожелания» навсегда |
| Перестановка + отбраковка, откат на гамильтонов цикл | просто `random.shuffle` | Исключения (супруги) делают наивный шафл неверным; цикл гарантирует решение, если оно есть |
| CSV, `;` + BOM | xlsx | Excel в русской локали открывает без танцев; нет зависимости от openpyxl |

## 2. Данные

```
games
  id INTEGER PK, chat_id INTEGER, title TEXT, status TEXT,          -- registration|drawn|finished|cancelled
  budget TEXT, event_at TEXT, reg_deadline TEXT,
  invite_code TEXT UNIQUE, created_by INTEGER, created_at TEXT,
  drawn_at TEXT, draw_seed TEXT, invite_message_id INTEGER

participants
  id INTEGER PK, game_id INTEGER FK, user_id INTEGER, username TEXT,
  display_name TEXT, wishes TEXT, about TEXT,
  joined_at TEXT, received_at TEXT, revealed_at TEXT
  UNIQUE(game_id, user_id)

pairs
  game_id INTEGER, giver_id INTEGER FK participants, receiver_id INTEGER FK participants
  UNIQUE(game_id, giver_id), UNIQUE(game_id, receiver_id)          -- каждый дарит ровно одному и получает от одного

exclusions
  game_id INTEGER, a_id INTEGER, b_id INTEGER                      -- «не дарят друг другу»

anon_messages
  id INTEGER PK, game_id INTEGER, from_id INTEGER, to_id INTEGER,
  text TEXT, created_at TEXT, delivered INTEGER DEFAULT 1

pairs_audit  -- для /resetdraw и разбора инцидентов
  id, game_id, giver_id, receiver_id, created_at
```

Индексы: `participants(game_id)`, `pairs(game_id)`, `anon_messages(game_id, from_id, to_id)`, `games(chat_id, status)`.

`status`: `registration` → (draw) → `drawn` → (close) → `finished`; `cancelled` — из любого состояния админом.
Отметки вручения живут в `participants.received_at`, отдельного статуса на пару не нужно.

## 3. Ключевые сценарии

### 3.1. Создание и регистрация

1. `/newgame` в группе → FSM-диалог: название → бюджет (можно «-») → дата вручения (можно «-») → дедлайн регистрации.
2. Бот создаёт `games` со `status=registration`, `invite_code` (8 символов base32), публикует в чат сообщение с deep-link кнопкой.
3. Участник жмёт кнопку → личка бота → `start=join_<code>` → строка в `participants`.
4. `/wishes` → FSM: пожелания → «о себе» → сохранение. `/cancel` в любой момент.

### 3.2. Жеребьёвка

```
/draw (админ, в группе или личке)
  ├─ проверки: статус registration, ≥3 участников, все исключения ссылаются на участников
  ├─ build graph: разрешённые рёбра i→j (i≠j, пара не в exclusions)
  ├─ attempt 1..N: shuffle(участники) → проверить, что перестановка допустима (отбраковка)
  ├─ если N попыток не хватило: backtracking-поиск гамильтонова цикла со случайным порядком
  ├─ нет решения → сообщение админу: какие участники «заперты» (степень 0), что делать
  ├─ запись pairs (в транзакции), status=drawn, drawn_at, draw_seed
  └─ DeliveryService: личка каждому дарителю (имя, пожелания, бюджет, дата)
       └─ недоставленные → отчёт админу
```

Свойства, которые держит `draw.py`: биекция (каждый ровно один раз дарит и получает), нет `i→i`, нет запрещённых рёбер, равномерность по допустимым перестановкам при отбраковке.

### 3.3. Анонимная переписка

Участник состоит максимум в одной паре как даритель и одной как получатель. `/ask <текст>`:
- если есть активное задание → сообщение уходит получателю;
- получатель отвечает `/ask` → уходит дарителю (маршрут по `pairs`);
- в тексте нет имён; лимит 20 сообщений на пару, дальше отказ.

### 3.4. Вручение и раскрытие

По умолчанию распределение не знает никто, включая организатора: `/draw` шлёт каждому только его получателя, `/pairs` и `/export full` требуют явного подтверждения, обычный `/export` выгружает состав без пар.

`/received` (или кнопка) → `received_at`, уведомление дарителю. Затем дарителю доступна кнопка «Раскрыть себя» → `revealed_at`, получателю приходит карточка.

### 3.5. Напоминания

Планировщик — `asyncio`-таск в том же процессе (интервал 10 минут), состояние — в БД (`games.reg_deadline`, `event_at`, `reminders_sent`). Никакого APScheduler: один цикл, идемпотентность через таблицу `reminders(game_id, kind, sent_at)`.

### 3.6. Изменение состава (v1.1)

`/join`, `/leave`, `/add`, `/kick` → `RosterService.announce(game_id, event, skip_user_id)`:
перечитывает участников из БД, собирает нумерованный список, рассылает всем, кроме
инициатора, с паузой 0.04 с на сообщение. Уведомление уходит и тем, кто ещё не
заполнил пожелания, — это же способ напомнить о себе.

### 3.7. Несколько игр у одного человека (v1.1)

`/wishes` без аргумента при 2+ открытых играх отвечает кнопками
(`pickwishes:<game_id>`); команды с текстом требуют номер: `/ask #3 текст`.
Разбор — `split_payload` в `handlers/game.py`, выбор — `_select` по списку
контекстов пары. Догадки «последняя игра» больше нет: неоднозначность всегда
показывается списком.

### 3.8. Догоняющие напоминания и дедлайн (v1.1)

Окно напоминания: `-6 ч < target - now <= window`. Если бот лежал и окно
прошло, напоминание всё равно уйдёт при первом тике (пока не истёк запас).
Отдельный вид `deadline_passed` уходит организатору один раз, когда
`reg_deadline` прошёл, и содержит число участников.

### 3.9. Удаление данных (v1.1)

`/purge` → подтверждение → `DELETE FROM games`; участники, пары, запреты,
анонимные сообщения и отметки напоминаний уходят каскадом (`ON DELETE CASCADE`,
`foreign_keys=ON`). Активные игры удалять нельзя.

### 3.10. Игра, созданная в личке (v1.3)

`/newgame` в личке пишет `chat_id = 0` (сентинел «чата нет»); `Game.has_chat`
отделяет такие игры от групповых. Приглашение не отправляется в чат: бот
возвращает организатору ссылку `?start=join_<code>`, тот пересылает её сам.
Публичные действия не падают, а меняют адресата: `/publish`
уходят в личку организатору с пометкой «перешли в чат», `/close` отвечает
только организатору. Ни схема БД, ни слои не меняются — это ветка в трёх
хендлерах и один флаг модели.

## 4. Права и безопасность

- `ADMIN_IDS` в `.env` — глобальные админы; `games.created_by` — админ конкретной игры.
- Проверка прав в декораторе `admin_only` (middleware), не в каждом хендлере.
- Пожелания/пары отдаются только админу игры; участник видит ровно своего получателя.
- Тексты от пользователей экранируются при HTML-разметке (`html.escape`), длина ограничена.
- Anti-flood: throttle-middleware только на callback_query (0.6 с на пользователя) — двойной клик не повторяет действие и не ломает диалог.
- Токен только из `.env`, `.gitignore` исключает `.env`, `*.db`, `venv/`, `logs/`.

## 5. Структура репозитория

```
docs/            spec.md · architecture.md · plan.md · tasks.md · decisions.md
src/
  bot_main.py    точка входа: config, dispatcher, роутеры, планировщик
  config.py      чтение .env, dataclass Settings
  const/text.py  все пользовательские тексты
  const/states.py FSM-состояния
  db/            schema.sql · database.py (aiosqlite pool-less) · repositories.py
  fsm/sqlite_storage.py  BaseStorage поверх таблицы fsm_states
  domain/draw.py       чистая жеребьёвка (+ исключения)
  domain/models.py     dataclass-модели домена
  services/      game_service.py · delivery_service.py · export_service.py · reminder_service.py
  handlers/      common.py · registration.py · game.py · admin.py · errors.py
  keyboards/     inline.py
deploy/          gusyatnik-bot.service · install.sh
tests/           test_draw.py · test_repositories.py · test_services.py
```

## 6. Обработка ошибок и наблюдаемость

- `handlers/errors.py`: `@router.errors()` — логирует трейсбек, отвечает пользователю «что-то пошло не так», процесс живёт.
- `TelegramForbiddenError` при рассылке — помечается как недоставка, не роняет жеребьёвку.
- Логи: `INFO` на значимые действия (создание игры, жеребьёвка, доставка N/M), `ERROR` — трейсбеки.
- Метрики не нужны (масштаб), но `journalctl -u gusyatnik-bot` должен быть читаемым.

## 7. Риски

| Риск | Митигация |
|------|-----------|
| Участник не запускал бота → задание не доставить | Требование deep-link-регистрации; отчёт админу о недоставке |
| Нерешаемая конфигурация исключений | Явная диагностика до записи в БД; игра остаётся в registration |
| Двойной `/draw` от двух админов одновременно | Транзакция + проверка статуса внутри неё; блокировка через `BEGIN IMMEDIATE` |
| SQLite и конкурентные записи | WAL, короткие транзакции, один процесс |
| Пользователь блокирует бота после жеребьёвки | Задание остаётся в БД, `/export` покажет пары |
