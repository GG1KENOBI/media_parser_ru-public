# Временно включает OpenSSH Server для настройки GeNA 2.0.
# Запускать на сервере 125 в админском PowerShell.
# По умолчанию порт 22 разрешён только с машины 192.168.10.59.
param(
    [string]$AllowedFrom = '192.168.10.59'
)

$ErrorActionPreference = 'Stop'

if (-not (Get-Service sshd -ErrorAction SilentlyContinue)) {
    try {
        Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 | Out-Null
    } catch {
        Write-Warning "Не удалось установить OpenSSH через Windows Update: $_"
        Write-Host 'Используйте офлайн-пакет OpenSSH-Win64.zip и install-sshd.ps1.'
        throw
    }
}

Set-Service sshd -StartupType Manual
Start-Service sshd

if (-not (Get-NetFirewallRule -DisplayName 'SSH temp' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'SSH temp' -Direction Inbound `
        -Protocol TCP -LocalPort 22 -RemoteAddress $AllowedFrom -Action Allow | Out-Null
}

# Широкое правило установщика не нужно: доступ ограничен $AllowedFrom.
Get-NetFirewallRule -DisplayName 'OpenSSH SSH Server (sshd)' `
    -ErrorAction SilentlyContinue | Disable-NetFirewallRule

Get-Service sshd | Select-Object Name, Status, StartType
Get-NetFirewallRule -DisplayName 'SSH temp' |
    Select-Object DisplayName, Enabled, Direction, Action
