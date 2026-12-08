# Развёртывание

> Запуск без Docker на сервере 125 (порт 5001, рядом со старым GeNA):
> см. [Нативный запуск Windows](native-windows.md).

## Требования

- Python 3.10+;
- PostgreSQL (новости, сервер 125);
- Ollama (LLM и эмбеддинги, сервер 113);
- доступ к SMB-папке отчётов;
- Node.js 18+ — только для сборки фронтенда;
- для production — Waitress + reverse proxy с HTTPS.

## 1. Настройки

Скопируйте `.env.example` в `.env` и заполните:

| Переменная | Обязательно | Назначение |
|---|---|---|
| `SECRET_KEY` | да | подпись сессий; `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GENA_DB_PASS` | да | пароль PostgreSQL |
| `REPORT_SHARE_PASS` | да | пароль SMB-папки отчётов |
| `ADMIN_PASSWORD` | нет | пароль администратора при первом создании БД |
| `OLLAMA_MODEL` | нет | модель сводок; сейчас `qwen3.6:latest` |
| `FLASK_DEBUG` | нет | в production `0` |
| `SESSION_COOKIE_SECURE` | нет | `1` только при работе по HTTPS |
| `USE_WAITRESS` | нет | `1` для production |
| `PORT` | нет | по умолчанию `5000` |
| `ALERT_WEBHOOK_URL` | нет | webhook для уведомлений о сбоях расписаний |
| `SCHEDULE_GRACE_HOURS` | нет | окно догоняющего запуска, по умолчанию `2` |
| `REDIS_URL` | production | `redis://redis:6379/0`; пусто — локальный fallback |
| `GENA_STATE_DB` | production | PostgreSQL URL состояния; пусто — SQLite |
| `QUEUE_NAME` | нет | имя RQ-очереди, по умолчанию `gena` |

### Состояние в PostgreSQL

Production-состояние (пользователи, архив, расписания, задания, Telegram)
хранится в PostgreSQL. Укажите `GENA_STATE_DB` и перенесите локальные данные:

```bash
python scripts/migrate_state_to_postgres.py --target "$GENA_STATE_DB"
```

Скрипт переносит users, app_settings, fewshot_examples, report_archive,
schedules, jobs, tg_channels, tg_posts. Исходный SQLite не изменяется.
Для проверки можно указать временный SQLite-таргет.

Для быстрого поиска по ленте Telegram (pg_trgm-индексы):

```bash
python scripts/ensure_tg_search_index.py
```

### Очередь Redis

`REDIS_URL` включает RQ-режим: web ставит задачи в очередь, worker их
выполняет, SSE читает прогресс из Redis Pub/Sub. Без `REDIS_URL`
приложение работает в локальном режиме (потоки + SQLite) — это удобно
для разработки, но не для production.

Модель сводок задаётся в `.env`:

```env
OLLAMA_MODEL=qwen3.6:latest
# Резервный вариант:
# OLLAMA_MODEL=qwen3.5:35b
```

## 2. Зависимости и фронтенд

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt

cd frontend
npm ci
npm run build
cd ..
```

`requirements.lock.txt` содержит зафиксированные версии прямых зависимостей
локальной сборки. Для полной воспроизводимости можно использовать
`pip freeze` с production-сервера.

Документация:

```bash
python -m mkdocs build --clean
```

## 3. Запуск

### Docker Compose (целевая схема)

Нужны Docker и внешний PostgreSQL (сервер 125). В `.env`:

```env
GENA_STATE_DB=postgresql+psycopg2://user:pass@192.168.10.125:5432/GENA_DB
REDIS_URL=redis://redis:6379/0
```

Затем:

```bash
docker compose up -d --build
```

Или одной командой на Windows (сборка + миграция + запуск + health):

```powershell
.\deploy\deploy_on_125.ps1
```

Поднимаются `redis` (AOF), `web` и `worker` (с планировщиком).
Модели и SMB-папку подключите volumes в `docker-compose.yml`.
Проверка: `curl http://localhost:5001/health` — `tasks_mode: redis`,
`redis: true`, `workers: 1`.

### Windows

```powershell
# терминал 1: Redis (Memurai/Docker) и web
.\deploy\run_prod.ps1
# терминал 2: worker + scheduler
.\deploy\run_worker.ps1
```

Для автозапуска используйте NSSM или Task Scheduler.

### Linux (systemd)

```bash
sudo cp deploy/gena.service deploy/worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now redis-server gena worker
```

Файлы рассчитаны на `/opt/gena` и пользователя `gena`.

### Reverse proxy и HTTPS

Пример nginx — `deploy/nginx-gena.conf`. Замените домен и пути к
сертификатам, затем:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

После включения HTTPS установите в `.env`:

```env
SESSION_COOKIE_SECURE=1
```

и перезапустите GeNA. Health-check доступен без авторизации:

```
GET /health
```

Он показывает состояние БД, свободное место, наличие каталога RAG,
`rag: true/false` (кэш 60 секунд), `tasks_mode`, `redis` и число `workers`.
В Redis-режиме при недоступном Redis health возвращает `503`.

## 4. Бэкапы

```bash
python scripts/backup.py --keep 14
```

Подробно — [`backup.md`](backup.md). Бэкап содержит `.env`, поэтому храните
архивы в защищённом месте. Если состояние уже в PostgreSQL, дополнительно
делайте `pg_dump` (см. `backup.md`).

## 5. Логи

- `logs/app.log` — приложение (ротация 20 МБ × 5);
- `logs/pipeline.log` — пайплайн и расписания (ротация 20 МБ × 5).

Старые логи можно архивировать в `logs/archive/`. Каталог `logs/` не
коммитится.

## 6. RAG

RAG-индекс — `web/chroma_db/`. На сервере 125 используется рабочий индекс.
Локальная копия может быть неполной/повреждённой (`Error loading hnsw index`);
в этом случае не запускайте полную переиндексацию без необходимости —
скопируйте `web/chroma_db` с 125 или пересоберите на сервере, где доступна
SMB-папка отчётов.

## 7. Обновление

```bash
git pull
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
python -m mkdocs build --clean
# при изменении Telegram-каталога:
python scripts/rebuild_tg.py
sudo systemctl restart gena worker   # Linux
# или перезапустите run_prod.ps1 + run_worker.ps1   # Windows
```

## 8. Проверка после развёртывания

```bash
curl -f https://gena.example.local/health
python -m pytest -q
cd frontend && npm run typecheck
```

Проверьте вручную:

- вход под администратором (пароль из `.env` → `ADMIN_PASSWORD`);
- загрузку новостей и генерацию сводки;
- Telegram-каталог и карту;
- создание расписания;
- RAG-поиск;
- скачивание отчёта.

## 9. Чек-лист безопасности

- [ ] `ADMIN_PASSWORD` сменён, `admin/admin` не работает;
- [ ] `SECRET_KEY` уникальный и не в git;
- [ ] `.env` не коммитится;
- [ ] HTTPS включён, `SESSION_COOKIE_SECURE=1`;
- [ ] `FLASK_DEBUG=0`;
- [ ] порт приложения закрыт снаружи, доступ только через reverse proxy;
- [ ] бэкапы настроены и проверено восстановление;
- [ ] `ALERT_WEBHOOK_URL` настроен (если нужны уведомления);
- [ ] у tgatlas нет лицензии — условия использования согласованы.
