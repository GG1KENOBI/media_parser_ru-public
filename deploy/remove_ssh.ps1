# Полностью выключает и удаляет временный SSH на сервере 125.
# Запускать в админском PowerShell на сервере (локально или по RDP).
# Внимание: если запустить по SSH, текущая сессия может оборваться.
param(
    [switch]$RemoveServer
)

$ErrorActionPreference = 'Continue'

Stop-Service sshd -ErrorAction SilentlyContinue
Set-Service sshd -StartupType Disabled -ErrorAction SilentlyContinue

Get-NetFirewallRule -DisplayName 'SSH temp' -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule

# Удаляем только ключ opencode@gena-125, остальные ключи не трогаем.
$keyFile = Join-Path $env:ProgramData 'ssh\administrators_authorized_keys'
if (Test-Path $keyFile) {
    $remaining = Get-Content $keyFile |
        Where-Object { $_ -notmatch 'opencode@gena-125' }
    if ($remaining) {
        Set-Content -Path $keyFile -Value $remaining -Encoding ascii
    } else {
        Remove-Item $keyFile -Force
    }
}

if ($RemoveServer) {
    $cap = Get-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 `
        -ErrorAction SilentlyContinue
    if ($cap -and $cap.State -eq 'Installed') {
        Remove-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 | Out-Null
    } else {
        Write-Host 'OpenSSH установлен офлайн (zip) — удалите папку OpenSSH-Win64 вручную при необходимости.'
    }
}

Get-Service sshd -ErrorAction SilentlyContinue | Select-Object Name, Status, StartType
Get-NetFirewallRule -DisplayName 'SSH temp' -ErrorAction SilentlyContinue |
    Select-Object DisplayName, Enabled
