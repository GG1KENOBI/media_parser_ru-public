#!/usr/bin/env bash
# Монтирование SMB-папки отчётов на хост (чтение и запись).
# Использование:
#   export SMB_USER='...'
#   export SMB_PASS='...'
#   sudo -E bash deploy/mount-smb.sh
set -euo pipefail

SHARE='//192.168.10.252/Public/!СВОДКИ/CC'
MOUNT='/mnt/gena-reports'

if [[ -z "${SMB_USER:-}" || -z "${SMB_PASS:-}" ]]; then
  echo "Задайте SMB_USER и SMB_PASS" >&2
  exit 1
fi

sudo mkdir -p "$MOUNT"
sudo mount -t cifs "$SHARE" "$MOUNT" \
  -o "username=${SMB_USER},password=${SMB_PASS},iocharset=utf8,vers=3.0"
echo "Смонтировано (rw): $SHARE -> $MOUNT"

# Для /etc/fstab:
# //192.168.10.252/Public/!СВОДКИ/CC /mnt/gena-reports cifs \
#   username=USER,password=PASS,iocharset=utf8,vers=3.0 0 0
