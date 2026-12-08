"""
Полное обновление Telegram-каталога одной командой.

Шаги:
  1. импорт разметки 11v2 из публичного снимка TG Atlas;
  2. сборка topics/regions/semantic в web/data/tg_map.json.

Использование:
    python scripts/rebuild_tg.py
    python scripts/rebuild_tg.py --skip-classify   # только пересобрать карту
"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(label, command):
    print(f'\n=== {label} ===', flush=True)
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f'Шаг «{label}» завершился с кодом {result.returncode}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--skip-classify', action='store_true')
    args = parser.parse_args()

    if not args.skip_classify:
        run(
            'Импорт разметки 11v2',
            [sys.executable, str(ROOT / 'scripts' / 'import_tgatlas_11v2.py'), '--apply'],
        )

    run(
        'Сборка карты',
        [sys.executable, str(ROOT / 'scripts' / 'build_tg_map.py')],
    )

    print('\nГотово: Telegram-каталог обновлён.')


if __name__ == '__main__':
    main()
