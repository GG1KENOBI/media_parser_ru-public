# Импорт runtime-данных GeNA 2.0 на новом сервере.
# Сначала клонируйте репозиторий в C:\GeNA2, затем:
#   powershell -ExecutionPolicy Bypass -File .\deploy\import_runtime.ps1 `
#       -Bundle D:\gena-runtime-....zip `
#       -StateDbUrl "postgresql+psycopg2://admin1:pass@127.0.0.1:5432/GENA_DB"
#
# -StateDbUrl необязателен, если в перенесённом .env уже правильный адрес.
# -ForceEnv перезаписывает существующий .env (по умолчанию он сохраняется как .env.from-bundle-*).

param(
    [Parameter(Mandatory = $true)][string]$Bundle,
    [string]$Target = 'C:\GeNA2',
    [string]$StateDbUrl = '',
    [switch]$ForceEnv,
    [switch]$SkipDb
)

$ErrorActionPreference = 'Stop'
$python = 'C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe'
if (-not (Test-Path $python)) {
    $python = (Get-Command python.exe -ErrorAction Stop).Source
}
$script = Join-Path $PSScriptRoot 'runtime_bundle.py'
$arguments = @($script, 'import', '--bundle', $Bundle, '--target', $Target)
if ($StateDbUrl) { $arguments += @('--state-db-url', $StateDbUrl) }
if ($ForceEnv) { $arguments += '--force-env' }
if ($SkipDb) { $arguments += '--skip-db' }

Write-Host "GeNA runtime import -> $Target"
& $python @arguments
exit $LASTEXITCODE
