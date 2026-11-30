# Frontend Dockerfile - Multi-stage build

# Stage 1: Build
FROM node:20-alpine AS builder

WORKDIR /app

# Копирование package.json и lock файла
COPY package.json package-lock.json ./

# Установка зависимостей ровно по lock-файлу.
#
# Раньше здесь был `npm install --frozen-lockfile` — такого флага у npm нет
# (это флаг yarn), ошибка уходила в /dev/null, и запасной `npm install` мог
# подтянуть версии новее зафиксированных. `npm ci` ставит строго то, что
# записано в package-lock.json. Кеш npm сохраняется между сборками, поэтому
# после правки зависимостей пакеты не качаются заново
RUN --mount=type=cache,target=/root/.npm \
    npm ci

# Копирование исходного кода
COPY . .

# Аргументы для сборки (API URL)
ARG VITE_API_URL=http://localhost:8000/api
ENV VITE_API_URL=$VITE_API_URL

# Сборка приложения
RUN npm run build

# Stage 2: Production с nginx
FROM nginx:alpine AS production

# Копирование собранного приложения
COPY --from=builder /app/dist /usr/share/nginx/html

# Копирование конфигурации nginx
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Порт
EXPOSE 80

# Запуск nginx
CMD ["nginx", "-g", "daemon off;"]
