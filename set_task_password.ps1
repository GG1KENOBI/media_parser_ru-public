# Один раз запустить на сервере через RDP в админском PowerShell.
# Регистрирует web GeNA2 и worker GeNA2Worker с сохранённым паролем user,
# чтобы они запускались при старте Windows без входа и переживали logoff.
# Пароль хранит Windows Task Scheduler, в файлы GeNA он не пишется.
#
# Пример для нового сервера:
#   .\set_task_password.ps1 -Root C:\GeNA2 -TaskUser "$env:COMPUTERNAME\user" `
#       -Pythonw C:\Users\user\AppData\Local\Programs\Python\Python312\pythonw.exe

param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [string]$TaskUser = "$env:COMPUTERNAME\user",
    [string]$Pythonw = 'C:\Users\user\AppData\Local\Programs\Python\Python312\pythonw.exe',
    [int]$Port = 5001
)

$ErrorActionPreference = 'Stop'
$user = $TaskUser
$pythonw = $Pythonw
if (-not (Test-Path $pythonw)) {
    throw "Не найден pythonw.exe: $pythonw. Укажите путь через -Pythonw."
}

$cred = Get-Credential -UserName $user `
    -Message 'Пароль Windows пользователя user (для автозапуска GeNA2)'
if (-not $cred) { throw 'Отменено' }
$password = $cred.GetNetworkCredential().Password
if (-not $password) { throw 'Пустой пароль' }

function Register-GenaTask($name, $arguments) {
    $action = New-ScheduledTaskAction -Execute $pythonw `
        -Argument $arguments -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
        -Settings $settings -User $user -Password $password `
        -RunLevel Highest -Force | Out-Null
    Start-ScheduledTask -TaskName $name
}

$webScript = "`"$(Join-Path $Root 'run_hidden.py')`""
$workerScript = "`"$(Join-Path $Root 'run_worker.py')`""
Register-GenaTask 'GeNA2' $webScript
Register-GenaTask 'GeNA2Worker' $workerScript
# Второй worker обслуживает только очередь сводок (приоритет над парсерами).
Register-GenaTask 'GeNA2Worker2' "$workerScript --priority"
# Третий worker добавляет мощность парсерам, пока второй занят сводками.
Register-GenaTask 'GeNA2Worker3' "$workerScript --no-scheduler"

$health = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 2
    try {
        $health = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 5
        if ($health.status -eq 'ok') { break }
    } catch { }
}

foreach ($name in 'GeNA2', 'GeNA2Worker') {
    (Get-ScheduledTask -TaskName $name).Principal |
        Select-Object @{n='Task';e={$name}}, UserId, LogonType, RunLevel
}
if ($health) { $health | ConvertTo-Json -Compress } else { 'HEALTH: no response' }
