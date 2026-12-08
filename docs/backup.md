# Резервное копирование и восстановление

## Что резервируется

| Данные | Путь | Размер (примерно) |
|---|---|---|
| Пользователи, архив, расписания, Telegram | `web/gena.db` | 22 МБ |
| RAG-индекс | `web/chroma_db/` | 290 МБ |
| Таксономия и раскладки карты | `web/data/` | 1,2 МБ |
| Экспорт Telegram | `web/static/tg/data/` | 1,7 МБ |
| Секреты | `.env` | < 2 КБ |

## Создание бэкапа

```bash
python scripts/backup.py --keep 7
```

Результат — `backups/gena-backup-YYYYMMDD-HHMMSS.zip`.
Скрипт:

- копирует SQLite через `sqlite3.backup` (безопасно на работающей БД);
- складывает ChromaDB, `web/data`, экспорт Telegram и `.env`;
- хранит только последние `--keep` архивов;
- пишет `manifest.json` с размерами.

Флаг `--skip-chroma` ускоряет бэкап, если RAG-индекс можно пересобрать.

> В архиве лежит `.env` с паролями. Храните бэкапы в защищённом месте и не
> выкладывайте в git.

### Расписание

Windows Task Scheduler:

```powershell
python C:\GeNA\scripts\backup.py --keep 14
```

Linux cron (каждый день в 02:30):

```cron
30 2 * * * cd /opt/gena && .venv/bin/python scripts/backup.py --keep 14 >> logs/backup.log 2>&1
```

## Восстановление

1. Остановите приложение.
2. Распакуйте архив во временную папку.
3. Верните файлы:

```bash
# SQLite
copy gena.db web\gena.db

# RAG-индекс (если нужен)
rmdir /s /q web\chroma_db
xcopy /e /i chroma_db web\chroma_db

# данные каталога
xcopy /e /i data web\data
xcopy /e /i telegram-data web\static\tg\data

# секреты — только если уверены, что не перезаписываете актуальные
copy .env .env
```

4. Запустите приложение и проверьте:

```bash
curl http://localhost:5001/health
```

5. Проверьте вход, список новостей, Telegram-каталог и RAG-поиск.

## PostgreSQL-состояние

Если `GENA_STATE_DB` указывает на PostgreSQL, `backup.py` автоматически
добавляет `state.dump` (если в системе есть `pg_dump`). Восстановление:

```bash
pg_restore --clean --if-exists --dbname "$GENA_STATE_DB" state.dump
```

Без `pg_dump` сделайте дамп вручную:

```bash
pg_dump --dbname "$GENA_STATE_DB" --format=custom --file state.dump
```

После восстановления проверьте `/health`: `db: true`, `tasks_mode`, `redis`.

## RAG-индекс

Локальная копия `web/chroma_db` может быть неполной или повреждённой
(ошибка `Error loading hnsw index`). На сервере 125 используется рабочий
индекс; при переносе окружения копируйте `web/chroma_db` с сервера, а не
пересобирайте локально без необходимости. Полная переиндексация 8 000+
DOCX-файлов занимает десятки минут и требует доступа к SMB-папке отчётов.
