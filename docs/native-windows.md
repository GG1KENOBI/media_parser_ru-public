# Нативный запуск на Windows (сервер 125)

Схема, по которой GeNA 2.0 запущена рядом со старым GeNA:

- старый GeNA — порт **5000**, папка `C:\Users\user\Desktop\media_parser_ru-main`;
- новый GeNA 2.0 — порт **5001**, папка `C:\GeNA2`;
- общая PostgreSQL `GENA_DB` на 125 (таблицы состояния + `texts`);
- модели и ChromaDB скопированы из старой папки;
- Redis не используется, задачи выполняются в памяти (`tasks_mode: memory`);
- LLM/эмбеддинги — Ollama на `192.168.10.113` (`qwen3.5:35b`, `all-minilm`).

Docker на 125 не требуется.

## 1. Что должно быть установлено

- Python 3.12 (`C:\Users\user\AppData\Local\Programs\Python\Python312`);
- PostgreSQL 17 с базой `GENA_DB`;
- Google Chrome (для Selenium-парсеров);
- доступ к `\\192.168.10.252\Public\!СВОДКИ\CC` из интерактивной сессии `user`.

## 2. Состав папки

```
C:\GeNA2\
  web\            код приложения и собранный фронтенд
  ParserbI\       41 парсер + selenium_helper + chromedriver-win64
  models*\        ML-модели
  web\chroma_db\  RAG-индекс (66k записей)
  scripts\        миграция состояния
  logs\           app.log, pipeline.log, stdout.log
  .env            настройки
  run_gena2.bat   запуск python -m web.app
```

## 3. Установка зависимостей

```powershell
$py = 'C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe'
& $py -m pip install -r C:\GeNA2\requirements.txt
```

Ключевые пакеты: `waitress`, `Flask-WTF`, `python-dotenv`, `psycopg2-binary`,
`rq`, `pgdumplib`, `chromadb`, `sentence-transformers`, `selenium`.

## 4. Настройки `.env`

Отличия от Docker-конфигурации:

```ini
PARSERS_DIR=C:/GeNA2/ParserbI
REDIS_URL=
GENA_STATE_DB=postgresql+psycopg2://admin1:***@192.168.10.125:5432/GENA_DB
REPORT_SHARE_PATH=\\192.168.10.252\Public\!СВОДКИ\CC
REPORT_SHARE_USER=Администратор
REPORT_SHARE_PASS=***
PARSER_TIMEOUT_SECONDS=900
PARSER_HTTP_TIMEOUT=25
USE_WAITRESS=1
WAITRESS_THREADS=16
PORT=5001
SESSION_COOKIE_SECURE=0
```

`REPORT_SHARE_USER` обязателен: пустое значение ломает `net use`.

## 5. Миграция состояния

Порядок важен: сначала локальная база (TG + парсеры), затем прод-база
старого GeNA (пользователи и архив отчётов — она главнее).

```powershell
cd C:\GeNA2
$env:GENA_STATE_DB = '<URL из .env>'

& $py scripts\migrate_state_to_postgres.py `
    --source sqlite:///C:/GeNA2/web/gena.db

& $py scripts\migrate_state_to_postgres.py `
    --source sqlite:///C:/Users/user/Desktop/media_parser_ru-main/web/gena.db
```

Скрипт сам создаёт недостающие таблицы, добавляет новые колонки и
сдвигает SERIAL-последовательности PostgreSQL (`reset_sequences`).

Для быстрого поиска по ленте Telegram (pg_trgm, индексы по тексту,
заголовку и каналу):

```powershell
& $py scripts\ensure_tg_search_index.py
```

Без индексов поиск по 26k постов занимает ~7 секунд, с ними — 0.05–0.4 с.

## Запуск и автозапуск

Приложение запускается через `pythonw.exe` и `run_hidden.py` — **без консольного
окна**, поэтому его нельзя случайно закрыть по Ctrl+C. Задача `GeNA2`
зарегистрирована от `user` (Interactive): так доступен SMB-диск отчётов.

Дополнительно каждые 5 минут работает задача `GeNA2Watchdog` (SYSTEM): если
порт 5001 не слушается, она запускает `GeNA2` заново. Лог: `logs\watchdog.log`.

### Если нужен запуск без входа в Windows

По умолчанию задача стартует при входе пользователя. Чтобы она работала
после перезагрузки без входа и переживала logoff, один раз выполните на
сервере через RDP в админском PowerShell:

```powershell
C:\GeNA2\deploy\set_task_password.ps1
```

Скрипт запросит пароль Windows пользователя `user` и зарегистрирует задачу
с `AtStartup` и сохранённым паролем (пароль хранит Task Scheduler, в файлы
GeNA он не пишется). После этого проверьте:

```powershell
(Get-ScheduledTask -TaskName GeNA2).Principal | Select UserId,LogonType
Invoke-RestMethod http://127.0.0.1:5001/health
```

Должно быть `LogonType: Password`.

Если пароль задавать не хотите — просто **отключайте RDP-сессию**, а не
выполняйте «Выйти из системы»: при logoff интерактивная задача остановится.

## Управление

```powershell
Start-ScheduledTask   -TaskName GeNA2
Stop-ScheduledTask    -TaskName GeNA2
Get-ScheduledTask     -TaskName GeNA2 | Select TaskName,State
Invoke-RestMethod     http://127.0.0.1:5001/health
```

Логи:

```
C:\GeNA2\logs\app.log
C:\GeNA2\logs\pipeline.log
C:\GeNA2\logs\stdout.log
```

Перезапуск:

```powershell
Stop-ScheduledTask -TaskName GeNA2
Get-NetTCPConnection -LocalPort 5001 -State Listen |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
Start-ScheduledTask -TaskName GeNA2
```

## 8. Обновление кода

1. Остановить задачу и процесс на 5001.
2. Сделать резервную копию `.env`, `web\gena.db` (если используется) и текущих
   файлов `web\app.py`, `web\services\*`.
3. Скопировать новый код в `C:\GeNA2` (не затирая `.env`, `models*`,
   `web\chroma_db`, `web\gena.db`).
4. Пересобрать frontend и заменить `web\static\dist`:

   ```powershell
   cd frontend
   npm ci
   npm run typecheck
   npm run build
   # результат уже в web/static/dist; скопировать его на 125
   ```
5. При новых зависимостях — `pip install -r requirements.txt`.
6. Запустить задачу и проверить:
   - `GET /health` — `status: ok`, `db: true`, `redis: true`, `workers >= 2`;
   - `GET /api/news/stats` — счётчик новостей за сегодня;
   - `GET /api/tasks?include_system=1` — системные задачи видны;
   - таблица `schedules` не пуста, если должны идти авто-сводки.
7. Проверить «Обзор»: карточки, активные задачи и автообновление.

## 9. Временный SSH

Включение и удаление — скриптами `deploy/enable_ssh_temp.ps1` и
`deploy/remove_ssh.ps1`. SSH нужен только для настройки; после удаления
приложение продолжает работать.

## 10. Известные ограничения

- публичные RSSHub-зеркала периодически отдают 503/timeout; для стабильности
  нужен свой VPS-relay (`tools/tg_relay.py`);
- Selenium-парсеры (6 источников, включая `parserbl_3/Lenta`) под SYSTEM/в
  headless иногда не догружают страницу; основной HTML-вариант Lenta
  (`parserbl_1`) работает;
- SMB-доступ есть только в интерактивной сессии `user`;
- health проверяет RAG в фоне (ChromaDB `count()` ~5 с на индексе 66k).

## 11. Доставка сводок

Раздел **«Доставка»** (`/app/delivery`) заменил две старые программы:

- почта «Обзор СМИ» через `smtp.rambler.ru` (SMTP-параметры и получатели
  задаются в `.env`);
- синхронизация DOCX на `\\192.168.11.250\Svodka_3A` с обновлением полей
  Word (расписание: `обзор` 23:45, `суточные` 10:00, `обзор` 10:00).

Подробно: [delivery.md](delivery.md). Старые GUI остановлены, задача
`Копирование сводок на сводка3а` отключена.

## 12. Redis-режим на 125

Docker на 125 недоступен, но очередь включена нативно:

- Redis 8.10.3 для Windows — служба `Redis` в `C:\Redis`;
- слушает только `127.0.0.1:6379`, AOF включён, доступ по паролю;
- `.env`: `REDIS_URL=redis://:ПАРОЛЬ@127.0.0.1:6379/0`;
- `tasks_mode: redis`; web больше не запускает встроенный планировщик;
- `GeNA2Worker` — worker с планировщиком; `GeNA2Worker2` — worker без
  планировщика, чтобы длинный TG-sync не блокировал доставку/pipeline;
- `GeNA2Watchdog` проверяет Redis, web и обоих worker'ов;
- Word COM и SMB остаются в Windows-процессах worker'ов.

Проверка:

```powershell
Get-Service Redis
Get-ScheduledTask -TaskName GeNA2,GeNA2Worker,GeNA2Worker2
Invoke-RestMethod http://127.0.0.1:5001/health
```

В health: `tasks_mode: redis`, `redis: true`, `workers: 2`. Если worker'ы
остановлены, web работает, но задачи ждут в Redis; watchdog поднимает их
каждые 5 минут.
