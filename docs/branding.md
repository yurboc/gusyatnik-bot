# Бренд и настройки бота

## Идея аватарки

Гусь в шарфе и с подарком — «свой среди своих»: турклуб, зима, обмен
подарками. Без текста и мелких деталей: силуэт читается в 40 px, а подарок
специально сдвинут внутрь, потому что Telegram обрезает аватарку в круг.

| Файл | Назначение |
|---|---|
| `docs/assets/bot-avatar-1024.png` | мастер-файл |
| `docs/assets/bot-avatar-512.png` | загружать в @BotFather (`/setuserpic`) |
| `tools/make_avatar.py` | генератор (Pillow, рисует в 3× и уменьшает) |

Палитра:

| Цвет | HEX | Где |
|---|---|---|
| хвойный тёмный | `#103A32` → `#07211C` | фон, градиент |
| кремовый | `#F6EFE0` | гусь |
| тень крыла | `#E2D6C0` | крыло, бант |
| оранжевый | `#F0853A` / `#CD6020` | подарок, клюв |
| шарф | `#D64E36` / `#B03826` | шарф |
| контур глаза | `#18221F` | глаз |

Перегенерировать:

```bash
python3 -m venv /tmp/art && /tmp/art/bin/pip install pillow
/tmp/art/bin/python tools/make_avatar.py   # из корня репозитория
```

## Тексты бота

| Поле | Лимит | Значение |
|---|---|---|
| Имя (`setMyName`) | 64 | `Гусятник` |
| Краткое описание (`setMyShortDescription`) | 120 | Тайный Санта для турклуба: честная жеребьёвка, пожелания и анонимные записки. |
| Описание (`setMyDescription`) | 512 | «Гусятник — тайный Санта для турклуба.» + как играть, `/newgame`, `/ask`, `/hint`, `/received`, `/reveal`, `/thanks` |

Применяются скриптом (идемпотентно, токен из `.env`):

```bash
cd src && python ../deploy/setup_bot.py
```

Скрипт печатает длины строк и ответы API — если текст перерос лимит,
он остановится до отправки.

## Что настраивается через API, а что руками

| Настройка | Через что | Значение |
|---|---|---|
| Имя, описания | `deploy/setup_bot.py` → Bot API | см. таблицу выше |
| Меню команд | сам бот при старте (`setup_commands`) | в личке — участнику, в группах — организатору |
| Аватарка | **только** @BotFather → `/setuserpic` | `docs/assets/bot-avatar-512.png` |
| Group privacy | @BotFather → `/setprivacy` | **Enabled** (по умолчанию): бот получает команды и ответы на свои сообщения, но не читает переписку чата |
| Разрешить добавление в группы | @BotFather → `/setjoingroups` | Enable (по умолчанию включено) |
| Inline-режим | @BotFather → `/setinline` | Disable — не нужен |
| Платежи | @BotFather → `/setpayments` | не подключать |
| Webhook | не нужен | long polling, `delete_webhook` при старте |

Privacy mode включён намеренно: боту не нужны чужие сообщения в чате, а
команды (`/newgame`, `/draw`) Telegram доставляет всегда.

## Проверка настроек

```bash
curl -s "https://api.telegram.org/bot$BOT_TOKEN/getMe" | jq '.result | {first_name, username, can_join_groups, can_read_all_group_messages}'
curl -s "https://api.telegram.org/bot$BOT_TOKEN/getMyDescription" | jq -r .result.description
curl -s "https://api.telegram.org/bot$BOT_TOKEN/getMyCommands" | jq -r '.result[].command'
```

Ожидаемо: `can_read_all_group_messages: false` (приватность включена),
`can_join_groups: true`, имя `Гусятник`.

## Тон общения

- Обращение на «ты», короткие фразы, без канцелярита и без эмодзи в каждой
  строке (эмодзи — только в заголовках: 🎁 задание, 🪿 итоги, 💌 записка).
- Ошибки объясняют, что сделать, а не что сломалось: «Регистрация закрыта»,
  «Для жеребьёвки нужно минимум 3 участника, сейчас 2».
- Организатору — отдельный набор команд, участнику — только его пять.
