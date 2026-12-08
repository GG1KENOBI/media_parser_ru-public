# API

Все эндпоинты требуют авторизации (сессия Flask-Login). Изменяющие запросы
(`POST`, `PUT`, `DELETE`) дополнительно требуют заголовок `X-CSRFToken` —
токен отдаётся в `<meta name="csrf-token">` и в скрытом поле формы входа.

Ошибки возвращаются как `{"error": "текст"}` с соответствующим HTTP-кодом.

## Новости

| Метод | Путь | Параметры | Ответ |
|---|---|---|---|
| GET | `/api/news` | `start`, `end`, `sources[]`, `search` | `{news, count}` |
| GET | `/api/news/stats` | — | `{ok, today, error}` — новостей за текущие сутки по `PDate` |
| GET | `/api/sources` | — | `{sources}` |

`start`/`end` — `YYYY-MM-DD HH:MM:SS`.

## Классификация и pipeline

| Метод | Путь | Тело | Ответ |
|---|---|---|---|
| POST | `/api/classify` | `{news, report_type, threshold, use_llm}` | `{results, classified_news, stage1_count, final_count}` |
| POST | `/api/classify_for_report` | `{news, report_type}` | `{classified_news, rubrics}` |
| POST | `/api/pipeline` | `{news, report_type, ml_threshold, group_threshold, rag_threshold, skip_grouping, clean_text}` | `{task_id}` |

## Отчёты и экспорт

| Метод | Путь | Тело | Ответ |
|---|---|---|---|
| POST | `/api/export` | `{report_type, classified_news?, news?}` | `{ok, save_path}` |
| POST | `/api/export_async` | то же | `{task_id}` |

## Задачи

| Метод | Путь | Ответ |
|---|---|---|
| GET | `/api/tasks` | `{tasks}` — задачи текущего пользователя |
| GET | `/api/tasks?include_system=1` | `{tasks}` — задачи пользователя **и системные** (парсеры, Telegram-sync) |
| GET | `/api/tasks/<id>` | задача |
| GET | `/api/tasks/<id>/stream` | SSE-поток прогресса |

## Расписания

| Метод | Путь | Тело |
|---|---|---|
| GET | `/api/schedule` | — |
| POST | `/api/schedule` | `{report_type, time, hours_back, skip_grouping, clean_text}` |
| PUT | `/api/schedule/<id>` | `{active, time}` |
| DELETE | `/api/schedule/<id>` | — |
| POST | `/api/schedule/run_now` | `{report_type, hours_back}` |

## База знаний

| Метод | Путь | Тело |
|---|---|---|
| GET | `/api/knowledge` | `?report_type=&decision=&active_only=` |
| POST | `/api/knowledge` | `{examples: [...]}` |
| PUT | `/api/knowledge/<id>` | `{decision, reasoning, is_active, report_type}` — редактирование решения |
| DELETE | `/api/knowledge/<id>` | — |
| POST | `/api/knowledge/batch` | `{decisions, report_type}` |

В интерфейсе «База знаний» кнопка **«Изменить»** открывает редактирование типа сводки,
решения `ДА/НЕТ` и обоснования. Изменения сохраняются через `PUT /api/knowledge/<id>`
и сразу попадают в следующие few-shot промпты.

## Telegram

| Метод | Путь | Ответ |
|---|---|---|
| GET | `/api/tg/posts/stats` | `{total, today, monitored, errors, synced, last_sync}` |
| GET | `/api/tg/stats` | статистика каталога каналов |
| POST | `/api/tg/posts/sync` | `{ok, task_id}` — поставить синхронизацию в очередь |

## Архив

| Метод | Путь | Параметры |
|---|---|---|
| GET | `/api/archive` | `page`, `per_page` |

## Отчёты в памяти

| Метод | Путь |
|---|---|
| GET | `/api/reports` |
| GET | `/api/reports/<name>` |
| POST | `/api/reports` |
| DELETE | `/api/reports/<name>` |
| POST | `/api/reports/<name>/add` |

## Настройки

| Метод | Путь | Тело |
|---|---|---|
| GET | `/api/settings` | — |
| POST | `/api/settings` | `{ml_thresholds, timeouts, custom_prompts}` |
| POST | `/api/settings/reset` | `{key}` |

## RAG

| Метод | Путь |
|---|---|
| GET | `/api/rag/stats` |
| POST | `/api/rag/search` |
| POST | `/api/rag/scan` |
| POST | `/api/rag/reindex` |
| POST | `/api/rag/cleanup` |
| POST | `/api/rag/full-reindex` |

## Пользователи

| Метод | Путь | Тело |
|---|---|---|
| GET | `/api/users` | — |
| POST | `/api/users` | `{username, password, full_name, role}` |
| PUT | `/api/users/<id>` | `{full_name, role, password, is_active}` |
| DELETE | `/api/users/<id>` | — |

## Прочее

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/me` | текущий пользователь |
| GET | `/api/help?doc=user|tech` | Markdown-документация в HTML |
