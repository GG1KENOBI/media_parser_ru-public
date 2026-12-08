# Запуск worker + scheduler GeNA на Windows.
# Требуется Redis (например, Memurai или Docker Redis) и REDIS_URL в .env.

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$env:FLASK_DEBUG = '0'
python -m web.worker
