# Архитектура

[Открыть интерактивную целевую схему](architecture-target.html)

## Целевая схема GeNA 2.0

```
Аналитик → Web (Flask) → Redis (RQ, AOF) → Worker + Scheduler
                │                              │
                └──────── PostgreSQL ──────────┘
                     texts · jobs · schedules · users · archive
                                   │
                         PipelineService / ReportService
                                   │
                     Ollama 113 (LLM, embeddings) · SMB 252 (DOCX)
```

Ключевой принцип: **web только принимает запросы и ставит задания в очередь**.
Сводку выполняет отдельный worker; рестарт web не прерывает идущую задачу.
Расписания и задания — строки в PostgreSQL, а не объекты в памяти.
SSE читает прогресс из Redis Pub/Sub.

## Компоненты

| Компонент | Технология | Назначение |
|---|---|---|
| Frontend | React + Vite + Tailwind + shadcn/ui | SPA: лента, сводка, pipeline, архив, настройки, Telegram |
| Web | Flask + SQLAlchemy | REST API, авторизация, постановка задач, SSE |
| Очередь | Redis + RQ | задания, статусы, Pub/Sub прогресса; AOF |
| Worker | отдельный процесс | PipelineService, ReportService, RAG-задачи |
| Scheduler | поток внутри worker | расписания из PostgreSQL, атомарный захват запуска |
| ML-модели | scikit-learn (pickle) | бинарный фильтр и рубрикация |
| LLM | Ollama `qwen3.6:latest` | доклассификация с контекстом |
| Embeddings | Ollama `all-minilm` | векторизация для RAG |
| Новостная БД | PostgreSQL `GENA_DB`, таблица `texts` | ~2 млн записей |
| БД состояния | PostgreSQL (production) / SQLite (local) | users, archive, fewshot, settings, schedules, jobs, Telegram |
| Векторный индекс | ChromaDB | заголовки прошлых сводок (вне фокуса схемы) |
| Файлы | SMB `\\192.168.10.252` | готовые DOCX-сводки |
| Контейнеры | Docker Compose | web + worker + redis на сервере 125 |

## Интерфейс «Обзор»

- Архив, задачи и суточные счётчики обновляются автоматически каждые **10 секунд**,
  а также при возврате фокуса на вкладку. Есть кнопка **«Обновить»**.
- В «Активных задачах» показываются и пользовательские, и системные задачи:
  парсеры, Telegram-sync, pipeline. Для этого frontend запрашивает
  `/api/tasks?include_system=1`.
- Суточные показатели: **«Новостей за сегодня»** (`/api/news/stats`, по `PDate`)
  и **«Постов TG за сегодня»** (`/api/tg/posts/stats`).
- В «Базе знаний» решение можно отредактировать: тип сводки, `ДА/НЕТ` и обоснование.

## Что уже реализовано

| Возможность | Целевое состояние | В коде |
|---|---|---|
| Web ставит задачи в очередь | Redis/RQ | да, при `REDIS_URL` |
| Worker — отдельный процесс | `python -m web.worker` | да |
| Scheduler в worker | атомарный захват в БД | да, `web/scheduler.py` |
| Состояние в PostgreSQL | `GENA_STATE_DB` | да, плюс миграция из SQLite |
| SSE из Redis | Pub/Sub | да, `RedisTaskManager.stream` |
| AOF очередь | Redis `--appendonly yes` | да, `docker-compose.yml` |
| Docker Compose | web + worker + redis | да |
| Локальный fallback | без Redis/PostgreSQL | да: in-memory + SQLite |
| Обзор | автообновление и системные задачи | да: polling 10 с, `include_system=1` |
| Суточные счётчики | новости и Telegram за день | да: `/api/news/stats`, `/api/tg/posts/stats` |
| База знаний | редактирование решений | да: `PUT /api/knowledge/<id>` + inline-редактор |

Полная целевая схема включается переменными:

```env
REDIS_URL=redis://redis:6379/0
GENA_STATE_DB=postgresql+psycopg2://user:pass@192.168.10.125:5432/GENA_DB
```

Без `REDIS_URL` приложение работает в локальном режиме (потоки + память),
без `GENA_STATE_DB` — с SQLite. Это удобно для разработки и тестов, но
production должен использовать Redis и PostgreSQL.

## Pipeline

1. ML-фильтр по порогу вероятности (scikit-learn, pickle).
2. Группировка похожих заголовков (`difflib` + нормализация).
3. LLM-доклассификация с few-shot примерами и RAG-контекстом.
4. Рубрикация и генерация DOCX.
5. Сохранение в SMB и запись в архив.

## Размещение

| Хост | Что работает |
|---|---|
| `192.168.10.125` | web + worker + Redis (Docker Compose), PostgreSQL |
| `192.168.10.113` | Ollama (CPU-only, без GPU) |
| `192.168.10.252` | SMB-хранилище отчётов |

## Состояние и устойчивость

- Расписания и задания хранятся в БД состояния и переживают рестарт.
- Если таблица `schedules` пуста, автоматические сводки не создаются: парсеры и Telegram продолжают собирать данные, но `report_archive` не пополняется. Текущий статус и план — [`status.md`](status.md).
- Worker при старте подхватывает очередь RQ; незавершённые задания видны в `jobs`.
- Пропущенный запуск догоняется в окне `SCHEDULE_GRACE_HOURS` (по умолчанию 2 часа).
- Второй worker не дублирует расписание: запуск атомарно захватывается в БД.
- SSE для web читает прогресс из Redis, а не из памяти процесса.
- При падении worker RQ возвращает задачу в очередь (по политике RQ).

## Вне фокуса схемы

ChromaDB, pickle-модели и парсеры остаются отдельными контурами.
Парсеры пишут в PostgreSQL `texts`; Ollama на 113 остаётся CPU-only.
