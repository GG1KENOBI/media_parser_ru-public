# GeNA 2.0 — медиа-мониторинг

Веб-АРМ для сбора, классификации и подготовки информационных сводок.
Новый интерфейс — React + Tailwind, бэкенд — Flask, данные — PostgreSQL (новости)
и SQLite (пользователи, архив, расписания, Telegram-каталог).

**Текущее состояние и список задач до рабочей версии:** [`docs/status.md`](docs/status.md).

## Что внутри

- лента новостей, сводка, отчёты, архив;
- **обзор** с автообновлением, активными задачами (включая парсеры и Telegram)
  и суточными счётчиками новостей/постов;
- **парсеры новостей** (ParserbI): 41 источник (HTML/RSS/Selenium),
  CRUD, сетка расписания, запуск выбранных, логи, удаление дубликатов,
  проверка БД;
- **посты Telegram**: лента, мониторинг каналов, индивидуальные интервалы,
  статистика; транспорт через RSSHub/VPS-relay/прокси (Telegram недоступен
  с ряда IP);
- ML/LLM-классификация и пайплайн подготовки отчётов;
- база знаний и RAG-поиск по архиву отчётов; редактирование решений аналитика;
- автоматические сводки по расписанию;
- Telegram-каталог с картой каналов (интегрированная страница и оригинальный TG Atlas);
- тёмная/светлая тема, командная палитра, документация MkDocs.

## Быстрый старт

```bash
# 1. Зависимости
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt
# 2. Настройки
copy .env.example .env            # Windows
# заполните SECRET_KEY, GENA_DB_PASS, REPORT_SHARE_PASS
# ADMIN_PASSWORD можно не задавать — при первом запуске будет сгенерирован

# 3. Сборка фронтенда
cd frontend
npm ci
npm run build
cd ..

# 4. Запуск
python -m web.app
```

Приложение: http://localhost:5055  
Документация: http://localhost:5055/docs

Пароль администратора хранится в `.env` → `ADMIN_PASSWORD`.
Сменить его: `python scripts/set_admin_password.py --generate`.

## Архитектура: два режима

**Локальный (по умолчанию):** SQLite + фоновые потоки. Удобно для разработки;
задачи и планировщик живут в процессе web.

**Production (целевая схема):** web + worker + Redis + PostgreSQL.

```env
REDIS_URL=redis://redis:6379/0
GENA_STATE_DB=postgresql+psycopg2://user:pass@192.168.10.125:5432/GENA_DB
```

```bash
# миграция состояния SQLite → PostgreSQL
python scripts/migrate_state_to_postgres.py --target "$GENA_STATE_DB"

# web + worker + redis
docker compose up -d --build
```

В production web только принимает запросы и ставит задачи в Redis, worker
выполняет pipeline и расписания, SSE читает прогресс из Redis. Подробно —
[`docs/architecture.md`](docs/architecture.md).

## Production

```bash
USE_WAITRESS=1 PORT=5000 python -m web.app
```

Production-настройки, HTTPS, systemd/nginx и бэкапы — в
[`docs/deployment.md`](docs/deployment.md).

## Перенос на другой сервер

Весь код и инструкция по переносу — в публичном репозитории
<https://github.com/GG1KENOBI/media_parser_ru-public>. Runtime-данные
(PostgreSQL, `.env`, ML-модели, RAG-индекс) собираются в отдельный bundle.

См. [`MIGRATION.md`](MIGRATION.md).

## Модель сводок

Сейчас используется `qwen3.6:latest` на Ollama 113 (эмбеддинги RAG — там же).
Переключение модели — переменная `OLLAMA_MODEL` в `.env` (резервный вариант —
`qwen3.5:35b`). Проверка: `GET http://192.168.10.113:11434/api/tags`.

Для LLM-этапов (классификация/дедуп/резюме/очистка) есть два бэкенда,
переключаются `LLM_BACKEND` в `.env`:

| `LLM_BACKEND` | Что это | Скорость (p3261+48) |
|---|---|---|
| `llamacpp` | ik_llama.cpp llama-server на 113:8082 — **прод** | ~12–18 с/вызов |
| `ollama` | Ollama /api/chat на 113:11434 — запасной путь | ~23 с/вызов |

Боевая конфигурация llama-server (systemd-юнит — `deploy/llama-server.service`,
скрипт — `deploy/start_llama_server.sh`). Приоритет — сводки: прод получает
28 физических ядер (8–17 на node 0 и 18–35 на node 1) и interleave-память,
чат — 8 ядер node 0 (`0-7`). `-tb 16` убирает барьерный overhead:

```bash
numactl --physcpubind=8-35 --interleave=all \
  llama-server -m <GGUF> -t 16 -tb 16 -c 32768 \
  --chat-template-file ~/llama_bench/scripts/qwen3_no_think.jinja \
  --host 0.0.0.0 --port 8082
```

Чат-инстанс для Open WebUI (порт 8084, алиас `qwen3.6-fast`) —
`deploy/start_llama_chat.sh`; он закреплён на ядрах `0-7` node 0.
Watchdog `deploy/chat_watchdog.sh` останавливает чат, пока 8082 обрабатывает
запрос, и поднимает его после 90 секунд простоя — так сводка не делит CPU
и память с чатом.

Замеры: устойчивая генерация сводки **~20,7–21,1 t/s** (300 токенов),
промпт 165 токенов ~1,1 с; чат отдельно — **~16,4 t/s**. 24 t/s бывает только
на коротких 8-токенных всплесках; при активном чате без watchdog сводка
падает до ~14,7 t/s.

Проверка сервера: `curl http://192.168.10.113:8082/health`.
При `LLM_FALLBACK_OLLAMA=1` приложение автоматически откатывается на Ollama,
если llama-server недоступен.

## Telegram-каталог

Основной интерфейс: `/app/telegram` — курируемые 779 новостных каналов с
постами и мониторингом. Публичный атлас: `/telegram/` — TG Atlas 0.8.1
(3463 канала, разметка 11v2, t-SNE от 23.11.2026, map-first интерфейс);
открывается кнопкой «Публичный атлас 3463» на странице Telegram.

Курируемые 779 каналов размечены таксономией TG Atlas 11v2: группа, тема,
`topic_path`, score и география импортируются из публичного снимка по
`@username`. Обновление каталога:

```bash
python scripts/rebuild_tg.py
```

`rebuild_tg.py` импортирует метки 11v2 и пересобирает раскладки карты
(`topics` / `regions` / `semantic`) в `web/data/tg_map.json`.

## Бэкапы

```bash
python scripts/backup.py --keep 7
```

Архив: `backups/gena-backup-*.zip` (SQLite, ChromaDB, данные каталога, `.env`).
Восстановление — [`docs/backup.md`](docs/backup.md).

## Проверки

```bash
cd frontend && npm run typecheck && npm run build
cd .. && pytest
```

## Структура

```
web/            Flask-приложение, модели, сервисы, шаблоны, статика
frontend/       React + Vite + Tailwind
scripts/        импорт, классификация, карта, бэкапы, обслуживание
docs/           MkDocs Material
models*/        ML-модели (не коммитятся)
web/gena.db     SQLite (не коммитится)
web/chroma_db/  RAG-индекс (не коммитится)
```

## Лицензия

Внутренний проект. Оригинальный фронтенд TG Atlas используется как есть;
в репозитории tgatlas нет файла лицензии — перед публикацией вне организации
условия нужно согласовать с автором.
