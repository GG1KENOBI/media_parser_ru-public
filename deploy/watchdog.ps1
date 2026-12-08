# Сторожевой таймер GeNA 2.0.
# Запускается задачей Windows от SYSTEM каждые 5 минут.
# Поднимает Redis, web GeNA2 и worker GeNA2Worker после падения/рестарта.

$log = 'C:\GeNA2\logs\watchdog.log'

function Write-Watchdog($message) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $message" |
        Out-File $log -Append -Encoding UTF8
}

$redis = Get-Service Redis -ErrorAction SilentlyContinue
if ($redis -and $redis.Status -ne 'Running') {
    Start-Service Redis -ErrorAction SilentlyContinue
    Write-Watchdog 'Redis was stopped, start attempted'
}

$listener = Get-NetTCPConnection -LocalPort 5001 -State Listen -ErrorAction SilentlyContinue
if (-not $listener) {
    $webTask = Get-ScheduledTask -TaskName 'GeNA2' -ErrorAction SilentlyContinue
    if (-not $webTask -or $webTask.State -ne 'Running') {
        Write-Watchdog 'port 5001 down, starting GeNA2'
        Start-ScheduledTask -TaskName 'GeNA2'
    }
}

foreach ($name in 'GeNA2Worker', 'GeNA2Worker2', 'GeNA2Worker3') {
    $workerTask = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($workerTask -and $workerTask.State -ne 'Running') {
        Write-Watchdog "$name not running, starting"
        Start-ScheduledTask -TaskName $name
    }
}
