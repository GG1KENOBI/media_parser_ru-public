# GeNA 2.0 — Техническая документация

**Система медиа-мониторинга и подготовки информационных сводок**

> Актуальная целевая схема — [architecture.md](architecture.md): web + worker + Redis + PostgreSQL. Локально допустим fallback (SQLite + потоки).

---

## Содержание

1. [Обзор системы](#обзор-системы)
2. [Архитектура](#архитектура)
3. [Потоки данных](#потоки-данных)
4. [Pipeline классификации](#pipeline-классификации)
5. [База данных](#база-данных)
6. [API endpoints](#api-endpoints)
7. [Сервисы](#сервисы)
8. [Парсеры](#парсеры)
9. [Конфигурация](#конфигурация)
10. [Развёртывание](#развёртывание)

---

## Обзор системы

GeNA (Generator of News Analytics) — система автоматического мониторинга русскоязычных СМИ, классификации новостей и генерации информационных сводок в формате DOCX.

**Ключевые возможности:**
- Сбор новостей из **72 источников** (RSS + web scraping)
- **4-этапный pipeline** классификации: ML → Группировка → LLM+RAG → Рубрикация
- **LLM-доклассификация** через Ollama (qwen3.6:latest)
- **Расписания и история задач** хранятся в БД состояния (SQLite локально / PostgreSQL в production) и переживают рестарт
- **RAG** из прошлых отчётов с Ollama embeddings (nomic-embed-text)
- **База знаний** (few-shot learning) — итеративное обучение на решениях аналитика
- Генерация **DOCX** с оглавлением, стилями, нумерацией страниц
- Сохранение на **сетевой диск** (SMB)
- Веб-интерфейс (**SPA**) с тёмной/светлой темой

---

## Архитектура

[Интерактивная целевая схема](architecture-target.html)

**Компоненты:**

| Компонент | Технология | Назначение |
|-----------|-----------|------------|
| Frontend | React + Vite + Tailwind + shadcn/ui | SPA: лента, сводка, pipeline, архив, настройки, Telegram |
| Backend | Flask + SQLAlchemy | REST API, роутинг, аутентификация |
| ML модели | scikit-learn (pickle) | Бинарная классификация + рубрикация |
| LLM | Ollama (qwen3.6:latest) | Доклассификация с контекстом |
| Embeddings | Ollama (all-minilm) | Векторизация для RAG |
| News DB | PostgreSQL | Хранение новостей от парсеров |
| DB состояния | SQLite локально / PostgreSQL production | Пользователи, архив, база знаний, расписания, задания |
| Network | SMB (\\\\192.168.10.252) | Хранение DOCX отчётов |

<details>
<summary>Graphviz исходник: architecture.dot</summary>

```
Файл: docs/architecture.dot
Рендеринг: dot -Tsvg architecture.dot -o architecture.svg
```
</details>

---

## Потоки данных

![Потоки данных](dataflow.svg)

### Поток сбора новостей
```
RSS/Web → Парсеры (40+) → JSON → gena_db.py → PostgreSQL (texts)
```

### Поток классификации
```
PostgreSQL → /api/news → /api/pipeline → ML → Группировка → LLM+RAG → Рубрикация → UI
```

### Поток генерации отчёта
```
Рубрицированные новости → report_builder.py → DOCX → network_share.py → SMB
```

---

## Pipeline классификации

![Pipeline](pipeline.svg)

### Этап 1: ML-фильтр (0% → 20%)

**Бинарная классификация** — отсеивает заведомо нерелевантные новости.

- **Модели:** scikit-learn, сохранённые в pickle
- **Порог:** настраивается ползунком (30-95%, по умолчанию 75%)
- **Варианты:**
  - `models/` → Экономика vs Мимо
  - `modelsSMI/` → Обзор СМИ vs Мимо
  - `modelsCHP/` → ЧП vs Мимо
- **Вход:** текст новости → `predict_proba` → probability
- **Выход:** только те, где probability ≥ threshold

### Этап 2: Группировка (20% → 35%)

**Объединяет дубликаты** об одном событии от разных источников.

- **Алгоритм:** `difflib.SequenceMatcher` по нормализованным заголовкам
- **Порог:** настраивается ползунком (30-85%, по умолчанию 55%)
- **Нормализация:** lowercase, удаление пунктуации, коллапс пробелов
- **Выход каждой группы:**
  - `mention_count` — сколько раз упоминалось
  - `mention_sources` — список источников
  - `similar_headlines` — альтернативные заголовки
  - Представитель — новость с самым длинным текстом

### Этап 3: LLM + RAG (35% → 80%)

**Доклассификация через LLM** с контекстом из базы знаний и прошлых отчётов.

#### LLM (Ollama qwen3.6:latest)
- **Промпт включает:**
  - Роль аналитика + тип сводки
  - Few-shot примеры из базы знаний (ДА/НЕТ + reasoning)
  - Информацию об упоминаемости (`mention_count`, `mention_sources`)
  - RAG-контекст из прошлых сводок (с баллами схожести)
- **Ответ:** JSON `[{id, decision: "ДА"/"НЕТ", reasoning}]`
- **Батчинг:** по 5 новостей за запрос

#### RAG (Retrieval-Augmented Generation)
- **Эмбеддинги:** Ollama `/api/embed` с моделью `all-minilm`
- **Хранение:** ChromaDB (коллекция `report_headlines`)
- **Поиск:** косинусная схожесть (чистый Python)
- **Порог:** настраивается ползунком (20-85%, по умолчанию 50%)
- **Fallback:** если эмбеддинги недоступны → `SequenceMatcher`
- **Логика для LLM:**
  - Совпадений ≥ порога → `[📁 Похожее: «...» (сх.=0.82)]` — поддерживает включение
  - Совпадений нет → `[📁 Похожих тем НЕ найдено — новая тема]` — оцени по сути
  - Балл >0.7 = очень похожая тема, 0.5-0.7 = частичное совпадение

### Этап 4: Рубрикация (80% → 100%)

**Распределение по тематическим рубрикам** — вторичная ML-классификация.

- **Модели:** scikit-learn (pickle), отдельные наборы для каждого типа
- **Рубрики:**
  - Экономика: 4 рубрики
  - Обзор СМИ: 30+ рубрик
  - ЧП: 20+ рубрик (типы инцидентов)

---

## База данных

![Схема БД](database.svg)

### PostgreSQL (GENA_DB) — Новости

```
Сервер: 192.168.10.125:5432
БД:     GENA_DB
```

| Поле | Тип | Описание |
|------|-----|----------|
| id | serial PK | ID записи |
| caption | text | Заголовок |
| text | text | Полный текст |
| source | int | ID источника (→ SOURCE_MAPPING) |
| pubDate | timestamp | Дата публикации |
| loadDate | timestamp | Дата загрузки |
| url | text | URL оригинала |

### БД состояния (SQLite локально / PostgreSQL production)

#### users
Аутентификация и роли (`admin` / `user`).

#### report_archive
История сгенерированных отчётов (кто, когда, файл, статус).

#### fewshot_examples
База знаний для few-shot learning LLM:
- `report_type` — тип сводки
- `decision` — ДА/НЕТ
- `caption` + `text_preview` — пример
- `reasoning` — обоснование
- `is_active` — можно деактивировать без удаления

#### report_news_index
RAG-индекс прошлых сводок:
- `headline` + `headline_lower` — заголовок (нормализованный для поиска)
- `embedding` — вектор от all-minilm (ChromaDB)
- `rubric`, `report_type`, `report_date` — метаданные

---

## API endpoints

### Новости
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/news` | Получение новостей с фильтрами (даты, источники, поиск) |
| POST | `/api/classify` | Бинарная ML-классификация |
| POST | `/api/classify_for_report` | Рубрикация по темам |

### Новости и Telegram
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/news/stats` | Количество новостей за текущие сутки по `PDate` |
| GET | `/api/tg/posts/stats` | Всего/за сегодня постов, каналы, ошибки, последняя синхронизация |

### Pipeline
| Метод | URL | Описание |
|-------|-----|----------|
| POST | `/api/pipeline` | Запуск 4-этапного pipeline (фоновая задача) |

Параметры:
```json
{
  "news": [...],
  "report_type": "Экономика",
  "ml_threshold": 0.75,
  "group_threshold": 0.55,
  "rag_threshold": 0.5
}
```

### Генерация отчётов
| Метод | URL | Описание |
|-------|-----|----------|
| POST | `/api/export` | Синхронная генерация DOCX |
| POST | `/api/export_async` | Асинхронная с прогрессом |

### Управление задачами
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/tasks` | Список задач пользователя |
| GET | `/api/tasks?include_system=1` | Задачи пользователя + системные (парсеры, Telegram) |
| GET | `/api/tasks/<id>` | Статус задачи |
| GET | `/api/tasks/<id>/stream` | SSE-поток прогресса |

### База знаний (Few-Shot)
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/knowledge` | Список примеров (фильтр: тип, решение) |
| POST | `/api/knowledge` | Добавить пример (с дедупликацией) |
| PUT | `/api/knowledge/<id>` | Обновить решение, обоснование, тип или активность |
| DELETE | `/api/knowledge/<id>` | Удалить пример |
| POST | `/api/knowledge/batch` | Пакетное добавление |

### RAG
| Метод | URL | Описание |
|-------|-----|----------|
| POST | `/api/rag/scan` | Сканирование DOCX с сетевого диска |
| GET | `/api/rag/stats` | Статистика индекса (кол-во, эмбеддинги) |
| POST | `/api/rag/reindex` | Дозаполнение эмбеддингов |
| POST | `/api/rag/search` | Поиск похожих (threshold) |

### Аутентификация
| Метод | URL | Описание |
|-------|-----|----------|
| GET/POST | `/login` | Страница входа |
| GET | `/logout` | Выход |
| GET | `/api/me` | Текущий пользователь |
| GET/POST/PUT/DELETE | `/api/users` | Управление пользователями (admin) |

### Архив
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/archive` | История отчётов (пагинация) |

### Фильтры
| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/filters` | Сохранённые фильтры источников |
| POST | `/api/filters` | Создать фильтр |
| DELETE | `/api/filters/<name>` | Удалить фильтр |

---

## Сервисы

### classifier.py — ML и LLM классификация

| Функция | Описание |
|---------|----------|
| `load_models(model_dir, rubrics)` | Загрузка pickle моделей (с кэшированием) |
| `classify_news_stage1(news, type, threshold)` | Бинарная ML-классификация |
| `classify_news_for_report(news, type)` | Рубрикация по подтемам |
| `classify_with_llm(news, type, examples)` | Устаревший vLLM endpoint |
| `classify_with_ollama(batch, type, rag_context)` | Ollama LLM с few-shot + RAG |
| `group_similar_news(items, threshold)` | Группировка дубликатов |
| `run_full_pipeline(items, type, thresholds)` | Оркестрация 4 этапов |

### rag.py — RAG-сервис

| Функция | Описание |
|---------|----------|
| `_get_embedding(text)` | Ollama /api/embed → float[] |
| `_cosine_similarity(a, b)` | Косинусное расстояние |
| `scan_report_directory(path)` | Индексация DOCX из сетевой папки |
| `find_similar_from_reports(headline, type, top_n, threshold)` | Поиск похожих (vector/text) |
| `reindex_embeddings()` | Дозаполнение эмбеддингов |

### report_builder.py — Генерация DOCX

| Функция | Описание |
|---------|----------|
| `generate_report_docx(news, type, date)` | Форматированный отчёт (TOC, стили) |
| `generate_simple_docx(news, type)` | Простой fallback-экспорт |

### network_share.py — Сетевой диск

| Функция | Описание |
|---------|----------|
| `save_to_network_share(filepath)` | Копирование на SMB (`\\192.168.10.252\...`) |
| `get_file_name(type, date)` | Генерация имени файла |

### tasks.py — Фоновые задачи

| Класс/Функция | Описание |
|---------|----------|
| `TaskManager` | Менеджер задач (in-memory, threading) |
| `Task` | Задача с progress, SSE listeners, cleanup |
| `create_task(name, func, args)` | Создание и запуск в daemon thread |

---

## Парсеры

### Структура
```
ParserbI/
├── parserbl_1/   # 20+ основных парсеров
│   ├── 1TV/      # Первый канал
│   ├── TASS/     # ТАСС
│   ├── RIA/      # РИА Новости
│   ├── Lenta/    # Lenta.ru
│   ├── ...
├── parserbl_2/   # 14 вторичных источников
│   ├── RBK/      # РБК
│   ├── Interfax/ # Интерфакс
│   ├── ...
├── parserbl_3/   # 6 специальных парсеров
│   ├── Vesti/    # Вести
│   └── ...
├── gena_db.py    # Загрузчик в PostgreSQL
└── config.ini    # Расписание запуска
```

### Паттерн парсера
Каждый парсер реализует:
```python
def get_links():
    """Получает список ссылок из RSS или web."""
    # yield (url, title, pub_date)

def get_resume(link):
    """Извлекает полный текст статьи."""
    # return {caption, text, loadDate, pubDate, source, url}
```

### Расписание
Из `config.ini`:
```ini
[Schedule]
times = 12:00, 15:00, 18:00, 21:00
```

---

## Конфигурация

Файл: `web/config.py`

| Параметр | Env переменная | По умолчанию | Описание |
|----------|---------------|-------------|----------|
| SECRET_KEY | SECRET_KEY | `gena-secret-...` | Ключ сессий Flask |
| DB_CONFIG | — | `192.168.10.125:5432` | PostgreSQL подключение |
| OLLAMA_URL | OLLAMA_URL | `http://192.168.10.113:11434/api/chat` | Ollama LLM endpoint |
| OLLAMA_MODEL | OLLAMA_MODEL | `qwen3.6:latest` | LLM модель |
| OLLAMA_EMBED_URL | OLLAMA_EMBED_URL | `http://192.168.10.113:11434/api/embed` | Embedding endpoint |
| OLLAMA_EMBED_MODEL | OLLAMA_EMBED_MODEL | `all-minilm` | Модель эмбеддингов |
| NETWORK_SHARE_BASE | REPORT_SHARE_PATH | `\\192.168.10.252\Public\!СВОДКИ\CC` | SMB путь для отчётов |

---

## Развёртывание

### Требования
- Python 3.10+
- PostgreSQL (для новостей)
- Ollama (для LLM + embeddings)
- Сетевой доступ к SMB share (для сохранения DOCX)

### Зависимости Python
```
Flask, Flask-Login, Flask-SQLAlchemy, Flask-WTF
python-dotenv
psycopg2-binary
python-docx
scikit-learn
requests
chromadb
markdown
waitress (для production)
```

Установка:
```bash
pip install -r requirements.txt
```

### Переменные окружения
Секреты в коде не хранятся. Скопируйте `.env.example` в `.env` и заполните:
- `SECRET_KEY` — случайная строка;
- `GENA_DB_PASS` — пароль PostgreSQL;
- `REPORT_SHARE_PASS` — пароль SMB-пользователя.

Без этих переменных приложение не запустится (fail-fast). Если БД пустая,
администратор создаётся с паролем из `ADMIN_PASSWORD` или со случайным,
который печатается в консоль один раз.

### Запуск
```bash
# Разработка
python -m web.app

# Production (Waitress)
USE_WAITRESS=1 PORT=5000 python -m web.app
```

### Структура файлов
```
media_parser_ru/
├── web/                    # Flask приложение
│   ├── app.py             # Роуты и API
│   ├── auth.py            # Аутентификация
│   ├── config.py          # Конфигурация
│   ├── database.py        # ORM модели
│   ├── services/          # Бизнес-логика
│   │   ├── classifier.py  # ML + LLM
│   │   ├── rag.py         # RAG-сервис
│   │   ├── report_builder.py  # DOCX
│   │   ├── network_share.py   # SMB
│   │   └── tasks.py       # Фоновые задачи
│   ├── static/            # CSS + JS
│   └── templates/         # HTML (Jinja2)
├── ParserbI/              # Парсеры (40+)
├── models/                # ML pickle модели
├── docs/                  # Документация + диаграммы
└── uishka.py             # Legacy PyQt5 GUI
```

---

## Диаграммы

Все диаграммы в формате Graphviz (.dot) находятся в `docs/`:

| Файл | Описание |
|------|----------|
| `architecture.dot` / `.svg` / `.png` | Архитектура системы |
| `pipeline.dot` / `.svg` / `.png` | 4-этапный pipeline классификации |
| `dataflow.dot` / `.svg` / `.png` | Потоки данных |
| `database.dot` / `.svg` / `.png` | Схема баз данных |

**Перегенерация диаграмм:**
```bash
cd docs/
dot -Tsvg architecture.dot -o architecture.svg
dot -Tpng -Gdpi=150 architecture.dot -o architecture.png
```
