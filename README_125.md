# GeNA 2.0 — сервер 125 (нативный запуск)

Краткая шпаргалка по рабочей установке.

## Доступ

- Новый GeNA: **http://192.168.10.125:5001** (вход `admin`, пароль — `.env` → `ADMIN_PASSWORD`).
- Старый GeNA: http://192.168.10.125:5000 — **не тронут**.
- Задача Windows: `GeNA2` (web, от `user`), `GeNA2Worker` (с планировщиком), `GeNA2Worker2` (без планировщика), `GeNA2Watchdog`.
- Redis 8.10.3 — локальная служба `Redis` на 125 (`127.0.0.1:6379`, AOF, пароль).
- **Доставка:** http://192.168.10.125:5001/app/delivery — почта «Обзор СМИ» и синхронизация DOCX на `\\192.168.11.250\Svodka_3A`. Старые GUI `structured_project` и `Служебная` остановлены.

## Папки и логи

```
C:\GeNA2\              приложение
C:\GeNA2\.env          настройки и секреты
C:\GeNA2\ParserbI\     41 парсер
C:\GeNA2\models*\      ML-модели
C:\GeNA2\web\chroma_db RAG-индекс
C:\GeNA2\logs\         app.log, pipeline.log, stdout.log
```

## Управление

```powershell
Start-ScheduledTask -TaskName GeNA2
Stop-ScheduledTask  -TaskName GeNA2
Get-ScheduledTask   -TaskName GeNA2 | Select TaskName,State
Invoke-RestMethod   http://127.0.0.1:5001/health
```

Перезапуск:

```powershell
Stop-ScheduledTask -TaskName GeNA2
Get-NetTCPConnection -LocalPort 5001 -State Listen |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
Start-ScheduledTask -TaskName GeNA2
```

## Важно

- Задача должна работать от `user` (Interactive), иначе нет доступа к SMB
  `\\192.168.10.252\Public\!СВОДКИ\CC`.
- Задача запускается через `pythonw` без консольного окна; watchdog
  `GeNA2Watchdog` поднимает её каждые 5 минут, если порт 5001 не слушается.
- По умолчанию задача стартует при входе пользователя. Для работы после
  перезагрузки без входа один раз выполните `C:\GeNA2\deploy\set_task_password.ps1`
  (запросит пароль `user`). Либо не делайте «Выйти из системы», а только
  отключайте RDP-сессию.
- PostgreSQL: `GENA_DB` на 192.168.10.125 (состояние + таблица `texts`).
- Redis: локальная служба `Redis` на 125, `tasks_mode: redis`, несколько worker'ов. Docker не используется.
- Поиск по ленте ускорен pg_trgm-индексами; при пересоздании БД выполните
  `python C:\GeNA2\scripts\ensure_tg_search_index.py`.
- Доставка: старые `scheduler_gui.py` / `sync_gui.py` остановлены, задача
  `Копирование сводок на сводка3а` отключена. Расписание и журнал — в разделе
  «Доставка».
- Redis используется в production: локальная служба `Redis` на 125,
  `tasks_mode: redis`, несколько worker'ов.
- Подробно: `docs/native-windows.md`.

## Обновление кода

1. Остановить задачу и процесс на 5001.
2. Скопировать новый код в `C:\GeNA2`, не затирая `.env`, `models*`,
   `web\chroma_db`, `web\gena.db`.
3. `pip install -r requirements.txt` при изменениях зависимостей.
4. Запустить задачу и проверить `/health`.

## Перенос на новый сервер

Полный код лежит в публичном репозитории
<https://github.com/GG1KENOBI/media_parser_ru-public>. Runtime-данные
(PostgreSQL, `.env`, модели, RAG-индекс) переносятся отдельным bundle.

Пошаговая инструкция: [`MIGRATION.md`](MIGRATION.md).
