# Backend Dockerfile
FROM python:3.12-slim

# Системные зависимости.
#
# Раньше здесь ставились gcc и libpq-dev — под сборку psycopg2 из исходников.
# В requirements.txt закреплён psycopg2-binary, он приходит готовым колесом
# вместе со своей копией libpq, и остальные зависимости (lxml, pillow, numpy,
# pandas, cryptography) тоже ставятся колёсами. Компилятор не нужен: без него
# образ меньше примерно на 200 МБ и слой ставится быстрее.
# gosu нужен в рантайме — через него entrypoint переключается на пользователя app.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gosu \
    && rm -rf /var/lib/apt/lists/*

# Создание non-root пользователя для безопасности
RUN addgroup --system app && adduser --system --ingroup app app

# Создание рабочей директории
WORKDIR /app

# Копирование файла зависимостей
COPY requirements.txt .

# Установка Python зависимостей. Версия gunicorn закреплена: без неё пересборка
# молча ставила новую мажорную версию (26 добавила управляющий сокет).
# Кеш pip сохраняется между сборками: при правке requirements.txt заново
# скачиваются только изменившиеся пакеты
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt "gunicorn==26.2.0"

# Каталоги для медиа, статики и логов — до копирования кода: слой не зависит
# от исходников и не пересобирается при каждой правке
RUN mkdir -p /app/media /app/staticfiles /app/logs \
    && chown -R app:app /app

# Копирование исходного кода (загруженные файлы исключены в .dockerignore
# и приходят монтированием каталогов)
COPY --chown=app:app . .

# Переменные окружения
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Порт
EXPOSE 8000

# Скрипт запуска (запускается root, переключается на app через gosu)
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

ENTRYPOINT ["/docker-entrypoint.sh"]
