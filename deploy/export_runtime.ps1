# Экспорт runtime-данных GeNA 2.0 в один zip (для переноса на новый сервер).
# Запускать на старом сервере из C:\GeNA2:
#   powershell -ExecutionPolicy Bypass -File .\deploy\export_runtime.ps1
#   powershell -ExecutionPolicy Bypass -File .\deploy\export_runtime.ps1 -Out D:\gena-backup -IncludeRuntime

param(
    [string]$Out = 'C:\GeNA2-backup',
    [switch]$IncludeRuntime,
    [switch]$IncludeLogs,
    [switch]$SkipDb
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = 'C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe'
if (-not (Test-Path $python)) {
    $python = (Get-Command python.exe -ErrorAction Stop).Source
}
$script = Join-Path $PSScriptRoot 'runtime_bundle.py'
$arguments = @($script, 'export', '--root', $root, '--out', $Out)
if ($IncludeRuntime) { $arguments += '--include-runtime' }
if ($IncludeLogs) { $arguments += '--include-logs' }
if ($SkipDb) { $arguments += '--skip-db' }

Write-Host "GeNA runtime export -> $Out"
& $python @arguments
exit $LASTEXITCODE
