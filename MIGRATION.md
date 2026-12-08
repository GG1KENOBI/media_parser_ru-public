# Перенос GeNA 2.0 на другой сервер

В публичном репозитории лежит **весь код**: web, frontend, ParserbI, скрипты, deploy, документация и собранный `web/static/dist`. В git не попадают только runtime-данные: `.env`, PostgreSQL, ML-модели, RAG-индекс, SQLite-состояние и модель AI-детектора. Для них есть отдельный bundle.

- Публичный репозиторий: <https://github.com/GG1KENOBI/media_parser_ru-public>
- Приватный репозиторий: <https://github.com/GG1KENOBI/media_parser_ru>
- Старый сервер: `192.168.10.125`, приложение в `C:\GeNA2`, web на `:5001`.
- Новый сервер: путь лучше оставить тем же — `C:\GeNA2`. Тогда все скрипты и scheduled tasks работают без правок.

## 1. Что переносится чем

| Что | Где | Как |
|---|---|---|
| Код, ParserbI, frontend, dist, deploy | GitHub | `git clone` |
| `.env` | bundle | копируется как есть |
| PostgreSQL `GENA_DB` (новости + состояние) | bundle | `pg_dump` / `pg_restore` |
| ML-модели `models*` | bundle | копирование |
| RAG-индекс `web/chroma_db` | bundle | копирование |
| AI-детектор `data/ai_detector` | bundle | копирование |
| SQLite `web/gena.db` (fallback) | bundle | копирование |
| `runtime/` (UIML, delivery) | bundle, опционально | `-IncludeRuntime` |
| Логи | bundle, опционально | `-IncludeLogs` |

Bundle содержит **секреты** (`.env`, пароль PostgreSQL в URL). Хранить и передавать его нужно как секрет, не выкладывать в GitHub.

## 2. Требования к новому серверу

- Windows Server 2019/2022 x64 (или Windows 10/11 для теста).
- Python 3.12: `C:\Users\user\AppData\Local\Programs\Python\Python312`.
- PostgreSQL 17 (клиентские утилиты `pg_dump`, `pg_restore`, `psql`).
- Google Chrome — для Selenium-парсеров.
- Redis (Memurai/Redis for Windows) — для production-очереди. Без Redis приложение запустится, но tasks будут в памяти, а несколько worker'ов не будут делить очередь.
- Доступ к SMB-ресурсам:
  - `\\192.168.10.252\Public\!СВОДКИ\CC` — сводки;
  - `\\192.168.11.250\Svodka_3A` — синхронизация DOCX;
  - `\\192.168.11.250\Spider` — UIML.
- Доступ к LLM: `http://192.168.10.113:8082` (llama-server) и/или Ollama `:11434`. Если 113 остаётся, адреса в `.env` не меняются.
- Свободное место: **не меньше 12 ГБ** (код + bundle + распакованные модели + dump). PostgreSQL `GENA_DB` сейчас ~4,5 ГБ, runtime-файлы ~1,8 ГБ.

## 3. Старый сервер: собрать bundle

Для согласованной копии (`web/chroma_db`, `runtime`) остановите все задачи GeNA на время экспорта. Это короткое окно обслуживания; если простой недопустим, можно остановить только worker'ы, но ChromaDB может попасть в момент записи.

```powershell
Stop-ScheduledTask -TaskName GeNA2Watchdog, GeNA2, GeNA2Worker, GeNA2Worker2, GeNA2Worker3
```

Соберите bundle (лучше на отдельный диск, не на системный):

```powershell
cd C:\GeNA2
powershell -ExecutionPolicy Bypass -File .\deploy\export_runtime.ps1 `
    -Out D:\gena-backup -IncludeRuntime
```

Что произойдёт:

1. В `D:\gena-backup\gena-runtime-YYYYMMDD_HHMMSS\` копируются `.env`, `models*`, `web/chroma_db`, `web/gena.db`, `data/ai_detector`, `ParserbI`, `runtime/`.
2. Через `pg_dump` снимается весь `GENA_DB` в `db/state.dump` (это и новости, и состояние: пользователи, отчёты, TG-каналы, спам/AI-метки).
3. Папка упаковывается в `gena-runtime-YYYYMMDD_HHMMSS.zip`, рядом пишется `.sha256`.

Проверьте размер и контрольную сумму:

```powershell
Get-ChildItem D:\gena-backup
Get-Content D:\gena-backup\gena-runtime-*.zip.sha256
```

Запустите задачи обратно:

```powershell
Start-ScheduledTask -TaskName GeNA2, GeNA2Worker, GeNA2Worker2, GeNA2Worker3, GeNA2Watchdog
```

Если `pg_dump` не найден, укажите PostgreSQL в PATH или запустите вручную:

```powershell
$env:PGPASSWORD = '<пароль из .env>'
& 'C:\Program Files\PostgreSQL\17\bin\pg_dump.exe' `
    -h 127.0.0.1 -p 5432 -U admin1 -d GENA_DB `
    -Fc --no-owner --no-privileges `
    -f D:\gena-backup\gena-state.dump
```

## 4. Новый сервер: код

Установите Git и клонируйте публичный репозиторий прямо в `C:\GeNA2`:

```powershell
git clone https://github.com/GG1KENOBI/media_parser_ru-public.git C:\GeNA2
cd C:\GeNA2
git log --oneline -3
```

Если `C:\GeNA2` уже существует и не пуст, клонируйте во временную папку и скопируйте содержимое, не затирая `.env` и runtime.

## 5. Новый сервер: PostgreSQL

Установите PostgreSQL 17. Создайте роль и пустую базу (пароль придумайте/возьмите из `.env`):

```powershell
$psql = 'C:\Program Files\PostgreSQL\17\bin\psql.exe'
& $psql -U postgres -c "CREATE ROLE admin1 LOGIN PASSWORD '<пароль>';"
& $psql -U postgres -c 'CREATE DATABASE "GENA_DB" OWNER admin1;'
```

Если база уже есть, пропустите. Расширение `pg_trgm` создаст import-скрипт; при необходимости:

```powershell
& $psql -U admin1 -d GENA_DB -c 'CREATE EXTENSION IF NOT EXISTS pg_trgm;'
```

## 6. Новый сервер: runtime bundle

Скопируйте zip на новый сервер (SMB/USB) и распакуйте скриптом:

```powershell
cd C:\GeNA2
powershell -ExecutionPolicy Bypass -File .\deploy\import_runtime.ps1 `
    -Bundle D:\gena-backup\gena-runtime-YYYYMMDD_HHMMSS.zip `
    -Target C:\GeNA2 `
    -StateDbUrl "postgresql+psycopg2://admin1:<пароль>@127.0.0.1:5432/GENA_DB"
```

Скрипт:

- копирует `.env` (существующий сохраняет как `.env.from-bundle-*`, если не указан `-ForceEnv`);
- копирует `models*`, `web/chroma_db`, `web/gena.db`, `data/ai_detector`, `ParserbI`, `runtime/`;
- создаёт базу при необходимости и восстанавливает `db/state.dump`;
- обновляет `GENA_STATE_DB` и `GENA_DB_HOST` в `.env`, если передан `-StateDbUrl`.

Если база восстанавливается вручную:

```powershell
$env:PGPASSWORD = '<пароль>'
& 'C:\Program Files\PostgreSQL\17\bin\pg_restore.exe' `
    -h 127.0.0.1 -p 5432 -U admin1 -d GENA_DB `
    --clean --if-exists --no-owner --no-privileges `
    D:\gena-backup\gena-runtime-...\db\state.dump
```

### 6.1. Точная копия production static и legacy-состояния

Дополнительно рядом с основным bundle лежит небольшой архив
`gena-prod-extras-YYYYMMDD.zip` (на 08.12.2026 — `Z:\GeNA2-backup\gena-prod-extras-20261208.zip`).
В нём:

- `web/static/tg/` — ровно те файлы TG Atlas, которые работали на 125;
- `web/static/dist/` — ровно тот собранный frontend, который работал на 125;
- `web/data/tg_taxonomy.json` — production-версия таксономии;
- `legacy/send_state.json` — файл из `DELIVERY_LEGACY_STATE`;
- `legacy/log.csv` — старый журнал доставки;
- `MANIFEST.txt` — пояснения.

Публичный репозиторий содержит более новую версию `web/static/tg` и исходников
frontend; в нём также есть `web/static/tg/snapshot`, которого не было на 125.
Если на новом сервере нужна **точная копия 125**, распакуйте extras и скопируйте
`web/static/tg` поверх клона (каталог `snapshot` при этом можно удалить).
`send_state.json` положите по пути из `DELIVERY_LEGACY_STATE` или обновите эту
переменную в `.env`. Обычно импорт legacy-состояния не нужен: таблицы
`email_deliveries` и `delivery_logs` уже есть в дампе PostgreSQL.

## 7. Новый сервер: зависимости

```powershell
cd C:\GeNA2
& 'C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe' -m pip install --upgrade pip
& 'C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe' -m pip install -r requirements.txt
```

Если используется venv, укажите его `pythonw.exe` при регистрации задач (см. ниже). Для Selenium установите Chrome; `webdriver-manager` сам скачает chromedriver, либо положите `chromedriver.exe` в `ParserbI\chromedriver-win64\`.

AI-детектор уже в bundle. Если его нет:

```powershell
python scripts\download_ai_detector.py
```

## 8. Новый сервер: `.env`

Проверьте и поправьте под новый сервер:

```ini
GENA_DB_HOST=127.0.0.1
GENA_STATE_DB=postgresql+psycopg2://admin1:<пароль>@127.0.0.1:5432/GENA_DB
REDIS_URL=redis://:<пароль>@127.0.0.1:6379/0
PARSERS_DIR=C:/GeNA2/ParserbI
UIML_EXPORT_DIR=C:\GeNA2\runtime\uiml_export

REPORT_SHARE_PATH=\\192.168.10.252\Public\!СВОДКИ\CC
DELIVERY_SOURCE=\\192.168.10.252\Public\!СВОДКИ\CC
DELIVERY_SYNC_DEST=\\192.168.11.250\Svodka_3A
SPIDER_SHARE=\\192.168.11.250\Spider

OLLAMA_URL=http://192.168.10.113:11434/api/chat
LLAMA_SERVER_URL=http://192.168.10.113:8082/v1/chat/completions
```

`REPORT_SHARE_*` и SMB-доступы должны работать под тем же пользователем, от которого запускаются tasks (обычно `user`). Проверьте:

```powershell
net use \\192.168.10.252\Public\!СВОДКИ\CC
net use \\192.168.11.250\Svodka_3A
```

## 9. Новый сервер: задачи Windows

Зарегистрируйте web, три worker'а и watchdog. Скрипт спросит пароль Windows-пользователя (он хранится только в Task Scheduler):

```powershell
cd C:\GeNA2
powershell -ExecutionPolicy Bypass -File .\set_task_password.ps1 `
    -Root C:\GeNA2 `
    -TaskUser "$env:COMPUTERNAME\user" `
    -Pythonw C:\Users\user\AppData\Local\Programs\Python\Python312\pythonw.exe
```

Watchdog (проверка Redis, порта 5001 и worker'ов каждые 5 минут):

```powershell
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument '-NoProfile -ExecutionPolicy Bypass -File C:\GeNA2\watchdog.ps1'
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName 'GeNA2Watchdog' -Action $action -Trigger $trigger `
    -User 'SYSTEM' -RunLevel Highest -Force
Start-ScheduledTask -TaskName 'GeNA2Watchdog'
```

## 10. Проверка после переноса

```powershell
Invoke-RestMethod http://127.0.0.1:5001/health
Get-ScheduledTask | Where-Object TaskName -like 'GeNA2*' | Select-Object TaskName, State
Get-NetTCPConnection -LocalPort 5001 -State Listen
```

Ожидается:

- `/health` → `status: ok`, `db: true`, `redis: true`, `rag: true`;
- открывается `http://<новый-ip>:5001`, вход работает;
- «Посты Telegram»: спам/AI-метки и фильтры на месте;
- ParserbI: запускается ручной парсер и появляются новости;
- «Доставка»: видит SMB-папку и умеет синхронизировать DOCX;
- UIML: создаётся выгрузка в `runtime\uiml_export`.

Проверьте логи:

```powershell
Get-Content C:\GeNA2\logs\stdout.log -Tail 50
Get-Content C:\GeNA2\logs\worker.log -Tail 50
Get-Content C:\GeNA2\logs\watchdog.log -Tail 20
```

## 11. Переключение и откат

1. Остановите задачи на старом сервере: `GeNA2`, `GeNA2Worker*`, `GeNA2Watchdog`.
2. Переключите DNS/IP или firewall так, чтобы пользователи шли на новый сервер.
3. Старый сервер не удаляйте 1–2 недели — это резервная копия.
4. Если что-то пошло не так: остановите задачи на новом сервере, верните трафик на старый, запустите задачи там.

## 12. Что не переносится автоматически

- пароль пользователя Windows для Task Scheduler — вводится заново;
- SMB-сессии и сетевые диски — проверяются/подключаются заново;
- Chrome и chromedriver — ставятся на новом сервере;
- LLM на 113 — если он остаётся, ничего менять не нужно;
- GitHub-доступ и SSH-ключи — на новом сервере настраиваются отдельно;
- `.env` из публичного репозитория отсутствует намеренно, он берётся только из bundle.

## 13. Если нужен только код

Без данных достаточно:

```powershell
git clone https://github.com/GG1KENOBI/media_parser_ru-public.git C:\GeNA2
cd C:\GeNA2
Copy-Item .env.example .env
# заполнить .env
python -m pip install -r requirements.txt
cd frontend; npm ci; npm run build; cd ..
python -m web.app
```

Но для полностью рабочего GeNA с пользователями, отчётами, TG-каналами, спам/AI-метками, RAG-индексом и моделями нужен bundle из раздела 3.
