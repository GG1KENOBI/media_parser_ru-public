# GeNA 2.0 — развёртывание на сервере 125 (Windows + Docker).
# Запускать из корня пакета:  .\deploy\deploy_on_125.ps1
# Требования: Docker Desktop (Linux containers), настроенный .env.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path '.env')) {
    throw "Не найден .env. Скопируйте .env.example и заполните секреты."
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker не найден в PATH. Установите Docker Desktop."
}
if (-not (Test-Path 'ParserbI')) {
    Write-Warning "Папка ParserbI не найдена — парсеры будут недоступны."
}

$state = (Get-Content '.env' | Where-Object { $_ -match '^GENA_STATE_DB=' }) -replace '^GENA_STATE_DB=', ''
if (-not $state) {
    throw "В .env не задан GENA_STATE_DB (PostgreSQL)."
}

Write-Host '==> Сборка образов'
docker compose build
if ($LASTEXITCODE -ne 0) { throw "docker compose build завершился с ошибкой" }

Write-Host '==> Миграция состояния SQLite -> PostgreSQL'
docker compose run --rm web python scripts/migrate_state_to_postgres.py --source sqlite:////app/web/gena.db
if ($LASTEXITCODE -ne 0) { throw "Миграция завершилась с ошибкой" }

Write-Host '==> Запуск web + worker + redis'
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up завершился с ошибкой" }

Write-Host '==> Ожидание health-check'
$health = $null
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 3
    try {
        $health = Invoke-RestMethod -Uri 'http://localhost:5001/health' -TimeoutSec 5
        if ($health.status -eq 'ok') { break }
    } catch { }
}
if (-not $health) { throw "Health-check не ответил на http://localhost:5001/health" }
$health | ConvertTo-Json -Compress

if ($health.tasks_mode -ne 'redis') { Write-Warning "tasks_mode=$($health.tasks_mode): проверьте REDIS_URL" }
if ($health.redis -ne $true) { Write-Warning "Redis недоступен" }
if ($health.workers -lt 1) { Write-Warning "Worker не зарегистрирован" }

Write-Host ''
Write-Host 'Готово. Приложение: http://<сервер>:5001/app'
Write-Host 'Пароль администратора — .env -> ADMIN_PASSWORD'
