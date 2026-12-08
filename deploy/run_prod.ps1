# Production-запуск GeNA на Windows через Waitress.
# Для автозапуска используйте NSSM или Task Scheduler.

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$env:USE_WAITRESS = '1'
$env:PORT = '5001'
$env:FLASK_DEBUG = '0'

Write-Host 'GeNA: запуск Waitress на порту 5001'
python -m web.app
