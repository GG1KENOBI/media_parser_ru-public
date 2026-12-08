"""
Резервное копирование GeNA.

Что попадает в архив:
  - web/gena.db          (SQLite, через backup API — безопасно на работающей БД)
  - web/chroma_db/       (RAG-индекс; можно отключить --skip-chroma)
  - web/data/            (таксономия и раскладки карты)
  - web/static/tg/data/  (экспорт Telegram для статической версии)
  - .env                 (секреты; архив содержит пароли — храните защищённо)

Использование:
    python scripts/backup.py
    python scripts/backup.py --skip-chroma
    python scripts/backup.py --keep 14

Восстановление — см. docs/backup.md.
"""

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / 'web' / 'gena.db'
CHROMA_DIR = BASE_DIR / 'web' / 'chroma_db'
DATA_DIR = BASE_DIR / 'web' / 'data'
TG_DATA_DIR = BASE_DIR / 'web' / 'static' / 'tg' / 'data'
ENV_PATH = BASE_DIR / '.env'
STATE_DB_URL = os.environ.get('GENA_STATE_DB', '').strip()


def add_file(zf, source, arcname, compress_type=zipfile.ZIP_DEFLATED):
    if source.exists():
        zf.write(source, arcname, compress_type=compress_type)
        return source.stat().st_size
    return 0


def add_tree(zf, source, arcname, compress_type=zipfile.ZIP_DEFLATED):
    if not source.exists():
        return 0, 0
    total = 0
    count = 0
    for file in source.rglob('*'):
        if file.is_file():
            rel = file.relative_to(source)
            zf.write(file, str(Path(arcname) / rel), compress_type=compress_type)
            total += file.stat().st_size
            count += 1
    return total, count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default=str(BASE_DIR / 'backups'))
    parser.add_argument('--keep', type=int, default=7, help='сколько архивов хранить')
    parser.add_argument('--skip-chroma', action='store_true')
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    archive = output_dir / f'gena-backup-{stamp}.zip'

    started = time.time()
    manifest = {
        'created_at': datetime.now().isoformat(timespec='seconds'),
        'host': os.environ.get('COMPUTERNAME') or os.uname().nodename,
        'files': {},
    }

    with tempfile.TemporaryDirectory() as tmp:
        db_copy = Path(tmp) / 'gena.db'
        if DB_PATH.exists():
            source = sqlite3.connect(str(DB_PATH))
            target = sqlite3.connect(str(db_copy))
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()

        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            if db_copy.exists():
                zf.write(db_copy, 'gena.db')
                manifest['files']['gena.db'] = db_copy.stat().st_size

            # Production-состояние в PostgreSQL: pg_dump, если доступен.
            if STATE_DB_URL.startswith('postgres'):
                pg_dump = shutil.which('pg_dump')
                if pg_dump:
                    dump_path = Path(tmp) / 'state.dump'
                    dump_url = STATE_DB_URL.replace(
                        'postgresql+psycopg2://', 'postgresql://', 1
                    )
                    result = subprocess.run(
                        [pg_dump, '--dbname', dump_url, '--format=custom',
                         '--file', str(dump_path)],
                        capture_output=True,
                        text=True,
                        timeout=600,
                    )
                    if result.returncode == 0 and dump_path.exists():
                        zf.write(dump_path, 'state.dump')
                        manifest['files']['state.dump'] = dump_path.stat().st_size
                    else:
                        print('WARNING: pg_dump завершился с ошибкой:', result.stderr[:300])
                else:
                    print('WARNING: pg_dump не найден; состояние PostgreSQL не включено в архив')

            size, count = add_tree(zf, DATA_DIR, 'data')
            manifest['files']['data'] = {'bytes': size, 'files': count}

            size, count = add_tree(zf, TG_DATA_DIR, 'telegram-data')
            manifest['files']['telegram-data'] = {'bytes': size, 'files': count}

            size = add_file(zf, ENV_PATH, '.env')
            manifest['files']['.env'] = size

            if not args.skip_chroma:
                size, count = add_tree(zf, CHROMA_DIR, 'chroma_db', zipfile.ZIP_STORED)
                manifest['files']['chroma_db'] = {'bytes': size, 'files': count}

            zf.writestr(
                'manifest.json',
                json.dumps(manifest, ensure_ascii=False, indent=2),
            )

    # Ротация
    archives = sorted(output_dir.glob('gena-backup-*.zip'), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in archives[args.keep:]:
        old.unlink(missing_ok=True)

    size_mb = archive.stat().st_size / 1024 / 1024
    print(f'Бэкап создан: {archive}')
    print(f'Размер: {size_mb:.1f} МБ | время: {time.time() - started:.1f} с')
    if args.skip_chroma:
        print('ChromaDB пропущена (--skip-chroma)')
    print(f'Архивов в хранилище: {min(len(archives), args.keep)} из {args.keep}')


if __name__ == '__main__':
    main()
