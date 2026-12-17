#!/bin/bash
set -e

# Ожидание базы данных
echo "Waiting for database..."
while ! python -c "import socket; socket.create_connection(('${DB_HOST:-db}', ${DB_PORT:-5432}), timeout=1)" 2>/dev/null; do
    sleep 1
done
echo "Database is ready!"

# Ожидание Redis
echo "Waiting for Redis..."
while ! python -c "import socket; socket.create_connection(('redis', 6379), timeout=1)" 2>/dev/null; do
    sleep 1
done
echo "Redis is ready!"

# Исправление прав на mounted volumes (entrypoint запускается от root)
echo "Fixing volume permissions..."
chown -R app:app /app/media /app/staticfiles /app/logs

# Передана команда — выполняем её вместо веб-сервера. Так запускается
# планировщик (см. docker-compose.yml). Раньше команда молча отбрасывалась:
# контейнер планировщика поднимал второй gunicorn, и регулярные задачи не
# выполнялись. Миграции и статику готовит backend, здесь они не нужны
if [ "$#" -gt 0 ]; then
    echo "Running command: $1"
    exec gosu app "$@"
fi

# Применение миграций (от имени app)
echo "Applying database migrations..."
gosu app python manage.py migrate --noinput

# Сбор статических файлов (от имени app)
echo "Collecting static files..."
gosu app python manage.py collectstatic --noinput

# Запуск сервера от имени non-root пользователя через gosu.
# Управляющий сокет gunicorn 26 создаётся в домашнем каталоге, а у системного
# пользователя app его нет (/nonexistent): в журнале была ошибка
# «Control server error: Permission denied». Сокет нужен только утилите
# gunicornc, поэтому он выключен
echo "Starting Gunicorn server..."
exec gosu app gunicorn real_estate_project.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers 3 \
    --threads 2 \
    --timeout 120 \
    --access-logfile - \
    --error-logfile - \
    --no-control-socket
