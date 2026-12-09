"""Записать SMB-учётку для синхронизации DOCX в C:\\GeNA2\\.env.

Запускать на сервере в обычном PowerShell:
    python scripts\\set_sync_credentials.py

Пароль вводится через getpass и не попадает в историю команд.
"""

from __future__ import annotations

import argparse
import getpass
import subprocess
import sys
from pathlib import Path

from dotenv import set_key

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / '.env'
DEFAULT_DEST = r'\\192.168.11.250\Svodka_3A'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--user', default='Администратор', help='SMB user, e.g. Администратор')
    parser.add_argument('--dest', default=DEFAULT_DEST, help='UNC destination')
    parser.add_argument('--restart', action='store_true', help='restart GeNA tasks after saving')
    args = parser.parse_args()

    if not ENV_PATH.exists():
        print(f'.env not found: {ENV_PATH}')
        return 1

    print(f'Destination: {args.dest}')
    print(f'User: {args.user}')
    password = getpass.getpass('SMB password: ')
    if not password:
        print('Empty password, cancelled')
        return 1

    try:
        subprocess.run(
            ['net', 'use', args.dest, '/delete', '/y'],
            capture_output=True,
            text=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
        )
        result = subprocess.run(
            ['net', 'use', args.dest, password, f'/USER:{args.user}', '/persistent:no'],
            capture_output=True,
            text=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        print('net use timed out; credentials were NOT saved')
        return 1

    print('net use rc:', result.returncode)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip())
    print('destination exists:', Path(args.dest).is_dir())
    if result.returncode != 0 or not Path(args.dest).is_dir():
        print('Connection failed; credentials were NOT saved')
        return 1

    set_key(str(ENV_PATH), 'DELIVERY_SYNC_USER', args.user, quote_mode='always')
    set_key(str(ENV_PATH), 'DELIVERY_SYNC_PASS', password, quote_mode='always')
    print('Saved DELIVERY_SYNC_USER / DELIVERY_SYNC_PASS to .env')

    if args.restart:
        for task in ('GeNA2', 'GeNA2Worker', 'GeNA2Worker2', 'GeNA2Worker3'):
            subprocess.run(['schtasks', '/end', '/tn', task], capture_output=True)
        for task in ('GeNA2', 'GeNA2Worker', 'GeNA2Worker2', 'GeNA2Worker3'):
            subprocess.run(['schtasks', '/run', '/tn', task], capture_output=True)
        print('GeNA tasks restarted')
    return 0


if __name__ == '__main__':
    sys.exit(main())
