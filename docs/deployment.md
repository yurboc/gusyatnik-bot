# Деплой

Три способа запустить бота на сервере: systemd (так крутится боевой экземпляр),
Docker Compose и одиночный контейнер. База и там, и там — SQLite в каталоге
`data/`, поэтому перенос между вариантами сводится к копированию файла.

## 1. systemd (рекомендуется для этого VPS)

```bash
sudo deploy/install.sh        # системный юнит в /etc/systemd/system
deploy/install.sh --user      # пользовательский юнит, без root
systemctl --user status gusyatnik-bot
journalctl --user -u gusyatnik-bot -f
```

`--user` требует включённого lingering: `sudo loginctl enable-linger $USER`.
Именно так работает текущий экземпляр (`gusyatnik-bot`, user-юнит).

## 2. Docker Compose

```bash
cp .env.example .env      # BOT_TOKEN, ADMIN_IDS, TIMEZONE
docker compose up -d --build
docker compose logs -f
```

Что внутри `docker-compose.yml`:

| Параметр | Значение | Почему |
|---|---|---|
| `env_file` | `.env` | токен и настройки не попадают в образ и в git |
| `volumes` | `./data:/app/data` | база и бэкапы остаются на хосте, работают обычные скрипты и `cp` |
| `restart` | `unless-stopped` | переживает падение и перезагрузку хоста |
| порты | нет | бот работает на long polling, входящие соединения не нужны |
| `stop_grace_period` | 20 с | aiogram успевает корректно закрыть сессию и БД |

Проверка конфигурации без запуска polling:

```bash
docker compose run --rm bot python bot_main.py --check
```

Обновление после `git pull`:

```bash
docker compose up -d --build
```

## 3. Одиночный контейнер (без compose)

```bash
docker build -t gusyatnik-bot .
docker run -d --name gusyatnik-bot \
  --restart unless-stopped \
  --env-file .env \
  -v "$PWD/data:/app/data" \
  gusyatnik-bot
docker logs -f gusyatnik-bot
```

## Решения по Docker: что выбрано и почему

Вопросы, которые обычно возникают при контейнеризации, и зафиксированные ответы.
Все они обратимы правкой одного файла.

| Вопрос | Решение | Альтернатива и цена |
|---|---|---|
| Где хранить базу? | bind-mount `./data:/app/data` | named volume: чище для оркестратора, но бэкап и инспекция требуют `docker cp`/`docker run`; на одном VPS bind удобнее |
| Кто внутри контейнера? | non-root `bot`, UID 10001 | root: проще с правами на bind-каталог, но лишний риск; при bind-каталоге хоста нужно один раз `chown -R 10001 data` |
| Базовый образ | `python:3.12-slim` | локально бот тоже работает на 3.12 (`venv312`); aiogram 3.34 требует Python >=3.11 |
| Как ставить зависимости? | отдельный слой из `requirements.txt` (без dev) | ставить `requirements-dev.txt`: в образе оказываются pytest/black, +40 МБ |
| Compose или `docker run`? | оба, compose — основной | только compose: теряется запуск одной командой без плагина |
| Публиковать порты? | нет | webhook-режим потребовал бы TLS и домен — вне scope (B-09) |
| Healthcheck в образе? | нет | `HEALTHCHECK` на long polling без HTTP-эндпоинта врёт; следить за `restart` и логами дешевле |
| Миграции БД? | схема применяется при старте (`CREATE TABLE IF NOT EXISTS`) | отдельный шаг миграций пока не нужен: одна табличная версия |
| Кто ходит в Telegram? | контейнер, как и systemd-сервис, только наружу | — |

Каталог `data/` должен принадлежать UID 10001, если бот пишет в bind-mount:

```bash
mkdir -p data && sudo chown -R 10001:10001 data
```

При первом запуске без этого шага бот упадёт с `unable to open database file`.

## Бэкапы

Копия на второй сервер включается файлом `deploy/backup.env` (образец —
`deploy/backup.env.example`, в git не попадает). Без него бэкап только локальный.
Копия не зашифрована и содержит персональные данные.

Скрипт `deploy/backup.py` делает онлайн-копию через `sqlite3.Connection.backup`:
копия согласована даже при работающем боте и не требует CLI `sqlite3`.
На хосте `sqlite3` установлен, но зависимость от него не нужна.

```bash
deploy/backup.sh                  # снимок в backups/, хранит 14 последних
crontab -e                        # 0 4 * * * cd /path/to/gusyatnik-bot && ./deploy/backup.sh >> logs/backup.log 2>&1
```

Настроено на этом сервере: ежедневно в 04:00, лог — `logs/backup.log`.

Восстановление:

```bash
systemctl --user stop gusyatnik-bot          # или docker compose down
cp backups/gusyatnik-2026-12-13-1910.db data/gusyatnik.db
rm -f data/gusyatnik.db-wal data/gusyatnik.db-shm
systemctl --user start gusyatnik-bot
```

## Перенос между systemd и Docker

1. Остановить текущий вариант.
2. Скопировать `data/gusyatnik.db` в соответствующий каталог (для Docker —
   `./data`, при необходимости `chown 10001:10001`).
3. Запустить новый вариант и проверить `--check` / лог `Run polling`.

Готовые команды и проверки — в разделах выше.
