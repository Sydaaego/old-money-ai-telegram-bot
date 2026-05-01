# Silver Surf Studio - Telegram AI Image Bot

Telegram-бот и Telegram WebApp для генерации, стилизации и редактирования изображений через AI-провайдеры. Проект рассчитан на коммерческий запуск: есть баланс генераций, WebApp с шаблонами, история результатов, платежи, реферальная механика, админ-команды, фоновые worker-задачи и Docker-деплой.

## Для кого проект

Проект подойдет тем, кто хочет быстро запустить собственный AI-сервис внутри Telegram:

- AI-портреты и стилизация фото.
- Генерация изображений по текстовому описанию.
- Редактирование готовых изображений через чат.
- Telegram WebApp с шаблонами и историей генераций.
- Продажа пакетов генераций.
- Реферальная система для органического роста.
- Админ-панель через команды Telegram и API.

## Что умеет бот

- Создает изображения по текстовому промту.
- Редактирует фото по инструкции пользователя.
- Генерирует изображения через WebApp-шаблоны.
- Отправляет готовый результат в Telegram-чат.
- Показывает историю генераций в WebApp.
- Позволяет повторить генерацию или отправить изображение на правку.
- Хранит баланс генераций пользователя.
- Выдает приветственный бонус новым пользователям.
- Поддерживает покупку пакетов генераций через YooKassa.
- Поддерживает реферальные бонусы.
- Собирает идеи пользователей для новых шаблонов.
- Дает администратору команды для аналитики, рассылок и управления пользователями.

## WebApp

WebApp открывается прямо внутри Telegram и содержит:

- Галерею визуальных шаблонов.
- Загрузку фото с preview.
- Экран процесса генерации.
- Экран результата.
- Историю готовых изображений.
- Профиль пользователя.
- Баланс генераций.
- Покупку пакетов.
- Реферальную ссылку.
- Адаптацию под мобильные экраны.

Важно: для production WebApp должен открываться по стабильному HTTPS-домену, например:

```env
WEBAPP_PUBLIC_URL=https://app.example.com/webapp
```

Временные tunnel-ссылки вроде `trycloudflare.com`, `lhr.life`, `localhost` и `127.0.0.1` не подходят для стабильного production-запуска.

## Стек

- Python 3.11
- FastAPI
- aiogram 3
- Celery
- PostgreSQL 16
- Redis 7
- Alembic
- Docker Compose
- Telegram WebApp SDK
- Vanilla JS + React через ESM
- YooKassa для платежей
- OpenRouter и другие AI-провайдеры

## Архитектура

Проект разделен на несколько сервисов:

- `api` - FastAPI, WebApp, REST API, healthcheck, платежи, история, профиль.
- `bot` - Telegram polling-бот на aiogram.
- `worker` - Celery worker для фоновых генераций.
- `db` - PostgreSQL.
- `redis` - брокер очередей, backend результатов и служебное хранилище.
- `cloudflared` - опциональный Cloudflare Tunnel через отдельный compose profile.

Типовой поток генерации:

```text
Telegram/WebApp -> API/Bot -> PostgreSQL -> Redis queue -> Celery worker -> AI provider -> result -> Telegram + WebApp history
```

## Надежность

В проекте уже предусмотрены базовые production-механизмы:

- `restart: unless-stopped` для сервисов Docker.
- Healthcheck для API, PostgreSQL и Redis.
- Отдельный worker для тяжелых генераций.
- Redis-очередь для сглаживания нагрузки.
- Закрытые наружу порты PostgreSQL и Redis.
- Лог-ротация Docker-контейнеров.
- Runtime-проверки готовности БД и Redis.
- Smoke-check после деплоя.
- Защита от двойного списания при ошибках генерации.
- Отправка результата в Telegram-чат, чтобы пользователь не зависел только от WebApp.

Это не означает, что сервис физически не может упасть. Надежность зависит от сервера, диска, RAM, внешних AI API, Telegram, DNS и платежного провайдера.

## Структура проекта

```text
app/
  api/                 FastAPI API и маршруты
  bot/                 Telegram-бот, handlers, keyboards, states
  core/                Конфиг, логирование, runtime checks
  db/                  SQLAlchemy models, session, enums
  services/            Бизнес-логика, AI-провайдеры, платежи, баланс
  webapp/              WebApp routes и static-файлы
  workers/             Celery app и фоновые задачи
alembic/               Миграции БД
scripts/               Deploy, диагностика, smoke-check
Dockerfile             Docker image приложения
docker-compose.yml     Production compose
.env.example           Пример настроек окружения
```

## Быстрый старт для разработчика

Создайте `.env`:

```bash
cp .env.example .env
```

Заполните минимум:

```env
TELEGRAM_BOT_USERNAME=your_bot_username
TELEGRAM_BOT_TOKEN=your_bot_token
ADMIN_TELEGRAM_IDS=123456789
SECRET_KEY=replace-with-random-secret
WEBHOOK_SECRET=replace-with-random-secret
POSTGRES_PASSWORD=replace-with-strong-password
REDIS_PASSWORD=replace-with-strong-password
WEBAPP_PUBLIC_URL=https://your-domain.example/webapp
OPENROUTER_ENABLED=true
OPENROUTER_API_KEY=your-openrouter-api-key
```

Запуск через Docker Compose:

```bash
chmod +x scripts/*.sh

docker compose up -d db redis
bash scripts/ensure_db_ready.sh

docker compose run --rm api alembic upgrade head
docker compose up -d --build api bot worker
```

Проверка:

```bash
docker compose ps
curl -s http://127.0.0.1:8000/api/health
bash scripts/smoke_check.sh
```

## Production-деплой

Рекомендуемый вариант production-доступа:

```text
Cloudflare DNS -> Caddy/Nginx на сервере -> 127.0.0.1:8000 -> api container
```

Пример Caddyfile:

```caddyfile
app.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Запуск деплоя:

```bash
cd /root/bot
chmod +x scripts/*.sh
bash scripts/deploy.sh
bash scripts/smoke_check.sh
```

Проверка после деплоя:

```bash
docker compose ps
curl -s http://127.0.0.1:8000/api/health
curl -s https://app.example.com/api/health
curl -s https://app.example.com/webapp | grep -E "Silver Surf Studio|main.js|app.css"
```

## Полный сброс БД и Redis

Осторожно: команда удаляет пользователей, платежи, баланс, историю генераций и Redis-данные.

```bash
cd /root/bot

docker compose down --volumes --remove-orphans
docker compose up -d db redis
bash scripts/ensure_db_ready.sh
docker compose run --rm api alembic upgrade head
docker compose up -d --build api bot worker
```

## Переменные окружения

Основные настройки находятся в `.env.example`.

Критичные переменные:

```env
TELEGRAM_BOT_USERNAME=
TELEGRAM_BOT_TOKEN=
ADMIN_TELEGRAM_IDS=
SECRET_KEY=
WEBHOOK_SECRET=
WEBAPP_PUBLIC_URL=
POSTGRES_PASSWORD=
REDIS_PASSWORD=
```

AI-провайдеры:

```env
OPENROUTER_ENABLED=true
OPENROUTER_API_KEY=
OPENROUTER_IMAGE_MODEL=google/gemini-3.1-flash-image-preview

NANO_BANANA_ENABLED=false
POLZA_ENABLED=false
STABILITY_ENABLED=false
```

Платежи YooKassa:

```env
YOOKASSA_ENABLED=false
YOOKASSA_SHOP_ID=
YOOKASSA_SECRET_KEY=
YOOKASSA_RETURN_URL=
```

Публичный WebApp URL:

```env
WEBAPP_PUBLIC_URL=https://app.example.com/webapp
```

Никогда не используйте в production:

```env
WEBAPP_PUBLIC_URL=http://localhost:8000/webapp
WEBAPP_PUBLIC_URL=http://127.0.0.1:8000/webapp
WEBAPP_PUBLIC_URL=https://temporary-tunnel.example/webapp
```

## Telegram-настройки

В BotFather нужно создать бота и получить токен.

Для WebApp нужен HTTPS-домен. После настройки домена укажите его в `.env`:

```env
TELEGRAM_BOT_USERNAME=YourBot
TELEGRAM_BOT_TOKEN=123456:token
WEBAPP_PUBLIC_URL=https://app.example.com/webapp
```

Если WebApp показывает старую страницу, проверьте:

```bash
grep -n "WEBAPP_PUBLIC_URL" .env
docker compose logs --tail=100 bot | grep webapp_public_url
curl -s https://app.example.com/webapp | grep -E "main.js|app.css"
```

Если Telegram открывает `no tunnel here :(`, почти всегда в `.env` осталась старая tunnel-ссылка.

## Админ-команды

Команды доступны Telegram ID из `ADMIN_TELEGRAM_IDS`.

Примеры:

```text
/admin
/admin user <telegram_id>
/admin add <telegram_id> <amount>
/admin sub <telegram_id> <amount>
/admin block <telegram_id>
/admin unblock <telegram_id>
/admin gen <telegram_id> [limit]
/admin pay <telegram_id> [limit]
/metrics
/broadcast <text>
```

## Диагностика

Быстрая проверка:

```bash
bash scripts/smoke_check.sh
```

Расширенная диагностика:

```bash
bash scripts/diagnose.sh
bash scripts/diagnose_db.sh
```

Логи:

```bash
docker compose logs --tail=100 api
docker compose logs --tail=100 bot
docker compose logs --tail=100 worker
docker compose logs --tail=100 db
docker compose logs --tail=100 redis
```

Healthcheck:

```bash
curl -s http://127.0.0.1:8000/api/health
```

Нормальный ответ:

```json
{"status":"ok","db":"ok","redis":"ok"}
```

## Типовые проблемы

`TelegramConflictError`

Запущено два экземпляра бота с одним Telegram token. Оставьте только один `bot` container или один локальный polling-процесс.

`password authentication failed for user postgres`

Docker volume PostgreSQL был создан со старым паролем. Либо верните старый пароль, либо сделайте полный сброс volumes.

`no tunnel here :(`

В `WEBAPP_PUBLIC_URL` осталась старая временная tunnel-ссылка. Используйте стабильный домен.

WebApp открывает старый дизайн

Сервер отдает старый `index.html` или контейнер API не пересобран. Проверьте версии CSS/JS в `/webapp` и выполните build без кэша.

Генерация долго висит

Проверьте worker, Redis, лимиты AI-провайдера и логи `worker`.

## Масштабирование

По умолчанию worker работает с `--concurrency=1`, чтобы не перегружать провайдера и сервер.

Если сервер и AI-лимиты позволяют, можно увеличить количество worker-контейнеров:

```bash
docker compose up -d --scale worker=2
```

Перед масштабированием проверьте RAM, CPU и лимиты AI API.

## Безопасность

Не публикуйте в GitHub:

- `.env`
- токены Telegram
- API-ключи AI-провайдеров
- YooKassa secret key
- дампы базы данных
- логи
- Docker volumes
- архивы и backup-файлы
- локальные tunnel-конфиги

В production держите PostgreSQL и Redis закрытыми на localhost:

```env
POSTGRES_BIND_HOST=127.0.0.1
REDIS_BIND_HOST=127.0.0.1
API_BIND_HOST=127.0.0.1
```

## Что получает покупатель

- Готовую Telegram AI-платформу для запуска под своим брендом.
- WebApp-интерфейс с галереей шаблонов.
- Telegram-бота с генерацией, редактированием и примерами промтов.
- Систему баланса и пакетов генераций.
- Интеграцию YooKassa.
- Реферальную механику.
- Админ-команды и аналитику.
- Docker-инфраструктуру для VPS.
- Скрипты диагностики и деплоя.

## Что нужно для коммерческого запуска

- VPS с Docker Compose.
- Домен с HTTPS.
- Telegram bot token.
- API-ключ AI-провайдера.
- YooKassa-аккаунт, если нужны реальные платежи.
- Настроенный `.env`.
- Один активный экземпляр Telegram polling-бота.

## Лицензия и продажа

Перед продажей или передачей проекта добавьте в репозиторий файл `LICENSE` и явно укажите условия использования: личное использование, коммерческое использование, перепродажа, поддержка, ограничения и ответственность.

Если проект продается как готовое решение, передавайте покупателю только код, документацию и `.env.example`. Реальные ключи и токены должны создаваться покупателем самостоятельно.
