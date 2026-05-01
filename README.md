# Business Bot 2

Telegram-бот с WebApp для генерации и редактирования изображений. Проект рассчитан на запуск на сервере через Docker Compose.

## Что входит

- FastAPI API и статический Telegram WebApp
- Telegram-бот на aiogram 3
- Celery worker для фоновых задач генерации
- PostgreSQL 16
- Redis 7
- Alembic-миграции
- Опциональный Cloudflare Tunnel через профиль `tunnel`

## Требования

- Docker и Docker Compose v2
- Домен с HTTPS для Telegram WebApp
- Токен Telegram-бота от BotFather
- API-ключ хотя бы одного провайдера генерации изображений

## Быстрый запуск на сервере

1. Скопируйте пример окружения:

```bash
cp .env.example .env
```

2. Заполните `.env`:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_BOT_USERNAME`
- `ADMIN_TELEGRAM_IDS`
- `SECRET_KEY`
- `WEBHOOK_SECRET`
- `WEBAPP_PUBLIC_URL`
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`
- ключ выбранного AI-провайдера

3. Включите один провайдер генерации. Например, OpenRouter:

```env
OPENROUTER_ENABLED=true
OPENROUTER_API_KEY=your-openrouter-api-key
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_IMAGE_MODEL=google/gemini-3.1-flash-image-preview
```

4. Запустите сервисы:

```bash
chmod +x scripts/*.sh
docker compose up -d db redis
bash scripts/ensure_db_ready.sh
docker compose run --rm api alembic upgrade head
docker compose up -d --build api bot worker
```

5. Проверьте состояние:

```bash
docker compose ps
bash scripts/smoke_check.sh
```

API по умолчанию доступен локально на сервере: `http://127.0.0.1:8000`.

## Обновление

```bash
git pull
bash scripts/deploy.sh
```

Скрипт запускает PostgreSQL и Redis, проверяет готовность базы, собирает контейнеры, применяет миграции и перезапускает `api`, `bot`, `worker`.

## Переменные окружения

Основные значения находятся в `.env.example`.

Внутри Docker Compose `DATABASE_URL` переопределяется на:

```env
postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}
```

Для локальных инструментов можно оставить `DATABASE_URL` в `.env`, но пароль должен совпадать с `POSTGRES_PASSWORD`.

Если задан `REDIS_PASSWORD`, Redis запускается с `--requirepass`, а приложение автоматически собирает Redis DSN из переменных окружения.

## Публичный доступ

Для продакшена обычно ставят Caddy, Nginx или Cloudflare Tunnel перед API. Внешний HTTPS-адрес WebApp укажите в:

```env
WEBAPP_PUBLIC_URL=https://your-domain.example/webapp
```

Порты PostgreSQL, Redis и API в `docker-compose.yml` по умолчанию привязаны к `127.0.0.1`, чтобы не открывать их в интернет.

## Cloudflare Tunnel

Cloudflare Tunnel не запускается по умолчанию. Чтобы использовать его, подготовьте конфиг Cloudflare на сервере и запустите профиль:

```bash
docker compose --profile tunnel up -d cloudflared
```

Пример `config.yml`:

```yaml
tunnel: YOUR_TUNNEL_ID
credentials-file: /home/nonroot/.cloudflared/YOUR_TUNNEL_ID.json
ingress:
  - hostname: your-domain.example
    service: http://api:8000
  - service: http_status:404
```

## Диагностика

```bash
bash scripts/diagnose.sh
bash scripts/diagnose_db.sh
docker compose logs -f api bot worker
```

Если PostgreSQL пишет `password authentication failed`, скорее всего старый Docker volume был создан с другим паролем. Для полного сброса данных:

```bash
docker compose down --volumes --remove-orphans
docker compose up -d db redis
bash scripts/ensure_db_ready.sh
docker compose run --rm api alembic upgrade head
docker compose up -d --build api bot worker
```

Эта команда удаляет данные базы и Redis. Не используйте ее на продакшене, если нужно сохранить пользователей, платежи и историю генераций.

## Что не публиковать

Не добавляйте в GitHub:

- `.env`
- логи
- виртуальные окружения Python
- архивы и бэкапы
- локальные бинарники и туннельные конфиги
- Docker volumes и дампы базы
