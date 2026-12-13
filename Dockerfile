# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Зависимости отдельным слоем: код меняется чаще, чем requirements.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src

# Непривилегированный пользователь; каталог данных — точка монтирования.
RUN useradd --create-home --uid 10001 bot \
    && mkdir -p /app/data \
    && chown -R bot:bot /app/data /app/src
USER bot

WORKDIR /app/src
VOLUME ["/app/data"]

# Проверка конфигурации и схемы без запуска polling:
#   docker run --rm --env-file .env -v "$PWD/data:/app/data" \
#     gusyatnik-bot python -u bot_main.py --check
CMD ["python", "-u", "bot_main.py"]
