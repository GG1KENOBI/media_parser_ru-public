r"""Экспорт и импорт runtime-данных GeNA 2.0.

Код приложения лежит в git, а это — всё, что в git не попадает:
.env, ML-модели, RAG-индекс, SQLite-состояние, модель AI-детектора,
ParserbI и, опционально, runtime-файлы. PostgreSQL дампится через pg_dump.

Примеры:
    python deploy/runtime_bundle.py export --out D:\gena-backup
    python deploy/runtime_bundle.py export --out D:\gena-backup --include-runtime
    python deploy/runtime_bundle.py import --bundle D:\gena-backup\gena-runtime-...zip ^
        --target C:\GeNA2 --state-db-url "postgresql+psycopg2://admin1:pass@127.0.0.1:5432/GENA_DB"

Скрипт использует только стандартную библиотеку Python и pg_dump/pg_restore.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

ROOT_DEFAULT = Path(__file__).resolve().parent.parent
MODEL_GLOB = 'models*'
CORE_DIRS = ('ParserbI', 'web/chroma_db', 'data/ai_detector')
OPTIONAL_DIRS = ('runtime', 'logs')
CORE_FILES = ('.env', 'VERSION.txt')
OPTIONAL_FILES = ('web/gena.db',)


def log(message: str) -> None:
    print(message, flush=True)


def dir_size(path: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
                count += 1
            except OSError:
                pass
    return count, total


def human(size: int) -> str:
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return f'{value:.1f} {unit}'
        value /= 1024
    return f'{value:.1f} TB'


def read_env(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not path.exists():
        return result
    for raw in path.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def write_env_value(path: Path, key: str, value: str) -> None:
    lines: list[str] = []
    if path.exists():
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    found = False
    for index, line in enumerate(lines):
        if line.startswith(f'{key}='):
            lines[index] = f'{key}={value}'
            found = True
    if not found:
        lines.append(f'{key}={value}')
    path.write_text('\n'.join(lines).rstrip() + '\n', encoding='utf-8')


def parse_db_url(url: str) -> dict[str, str] | None:
    """Разбирает postgresql+psycopg2://user:pass@host:port/db без psycopg2."""
    if not url:
        return None
    value = url.strip()
    if value.startswith('postgresql+') or value.startswith('postgres+'):
        value = value.split('://', 1)[0].split('+', 1)[0] + '://' + value.split('://', 1)[1]
    match = re.match(
        r'^(?:postgres|postgresql)://(?P<user>[^:]*):(?P<password>.*)@'
        r'(?P<host>[^:/]+):(?P<port>\d+)/(?P<database>.+)$',
        value,
    )
    if not match:
        return None
    parts = {key: unquote(val) for key, val in match.groupdict().items()}
    if not parts.get('user'):
        return None
    parts['database'] = parts['database'].split('?', 1)[0]
    return parts


def resolve_db_url(env: dict[str, str]) -> str:
    """GENA_STATE_DB, либо собирает URL из GENA_DB_* (на случай пустого state)."""
    url = env.get('GENA_STATE_DB', '').strip()
    if url:
        return url
    user = env.get('GENA_DB_USER', '').strip()
    password = env.get('GENA_DB_PASS', '').strip()
    host = env.get('GENA_DB_HOST', '').strip()
    database = env.get('GENA_DB_NAME', '').strip()
    port = env.get('GENA_DB_PORT', '5432').strip() or '5432'
    if user and host and database:
        return (
            f'postgresql://{quote(user, safe="")}:{quote(password, safe="")}@'
            f'{host}:{port}/{quote(database, safe="")}'
        )
    return ''


def find_pg_tool(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidates: list[str] = []
    for base in (r'C:\Program Files\PostgreSQL', r'C:\Program Files (x86)\PostgreSQL'):
        candidates.extend(glob.glob(os.path.join(base, '*', 'bin', name)))
    if not candidates:
        return None
    bin_candidates = [path for path in candidates if '\\bin\\' in path.lower()]
    if bin_candidates:
        candidates = bin_candidates

    def version_key(path: str) -> tuple[int, ...]:
        match = re.search(r'PostgreSQL[\\/](\d+)', path, re.IGNORECASE)
        return tuple(int(x) for x in match.group(1).split('.')) if match else (0,)

    return max(candidates, key=version_key)


def copy_tree(src: Path, dst: Path) -> None:
    log(f'  copy {src} -> {dst}')
    shutil.copytree(
        src,
        dst,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.git'),
    )


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    log(f'  copy {src} -> {dst}')
    shutil.copy2(src, dst)


def dump_state_db(env: dict[str, str], stage: Path) -> dict[str, str] | None:
    url = resolve_db_url(env)
    if not url:
        log('WARN: GENA_STATE_DB/GENA_DB_* is empty, state database dump skipped')
        return None
    db = parse_db_url(url)
    if not db:
        log(f'WARN: cannot parse GENA_STATE_DB ({url.split("@")[0]}...), dump skipped')
        return None
    pg_dump = find_pg_tool('pg_dump.exe') or find_pg_tool('pg_dump')
    if not pg_dump:
        log('WARN: pg_dump not found, state database dump skipped')
        return None
    target = stage / 'db' / 'state.dump'
    target.parent.mkdir(parents=True, exist_ok=True)
    log(f'  pg_dump {db["database"]}@{db["host"]}:{db["port"]} -> {target}')
    child_env = os.environ.copy()
    child_env['PGPASSWORD'] = db['password']
    cmd = [
        pg_dump,
        '--host', db['host'],
        '--port', db['port'],
        '--username', db['user'],
        '--dbname', db['database'],
        '--format=custom',
        '--no-owner',
        '--no-privileges',
        '--file', str(target),
    ]
    result = subprocess.run(cmd, env=child_env, text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(f'pg_dump failed: {result.stderr.strip()[:800]}')
    log(f'  dump size: {human(target.stat().st_size)}')
    return {
        'host': db['host'],
        'port': db['port'],
        'database': db['database'],
        'user': db['user'],
        'file': 'db/state.dump',
        'bytes': target.stat().st_size,
    }


def make_zip(stage: Path, zip_path: Path) -> None:
    log(f'  packing -> {zip_path}')
    files = [path for path in stage.rglob('*') if path.is_file()]
    total = len(files)
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        for index, path in enumerate(files, 1):
            archive.write(path, path.relative_to(stage).as_posix())
            if index % 200 == 0 or index == total:
                log(f'    {index}/{total} files')


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def export(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    out_dir = Path(args.out).resolve()
    if not root.exists():
        raise SystemExit(f'Root not found: {root}')
    env = read_env(root / '.env')
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    stage = out_dir / f'gena-runtime-{stamp}'
    zip_path = out_dir / f'gena-runtime-{stamp}.zip'

    items: list[tuple[str, Path]] = []
    for name in CORE_FILES:
        path = root / name
        if path.exists():
            items.append(('file', path))
        elif name == '.env':
            log('WARN: .env not found, bundle will be incomplete')
    for name in OPTIONAL_FILES:
        path = root / name
        if path.exists():
            items.append(('file', path))
    for pattern in (MODEL_GLOB,):
        for path in sorted(root.glob(pattern)):
            if path.is_dir():
                items.append(('dir', path))
    for name in CORE_DIRS:
        path = root / name
        if path.exists():
            items.append(('dir', path))
        else:
            log(f'WARN: {name} not found, skipped')
    if args.include_runtime:
        for name in OPTIONAL_DIRS[:1]:
            path = root / name
            if path.exists():
                items.append(('dir', path))
    if args.include_logs:
        path = root / 'logs'
        if path.exists():
            items.append(('dir', path))

    unique: dict[str, tuple[str, Path]] = {}
    for kind, path in items:
        unique[str(path)] = (kind, path)
    items = list(unique.values())

    total_bytes = 0
    for kind, path in items:
        total_bytes += path.stat().st_size if kind == 'file' else dir_size(path)[1]
    log(f'Bundle: {len(items)} items, {human(total_bytes)} before DB dump')
    out_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(out_dir).free
    if free < total_bytes * 1.1:
        log(f'WARN: free space {human(free)} may be too low for {human(total_bytes)}')

    if args.dry_run:
        for kind, path in items:
            log(f'  {kind}: {path}')
        if env.get('GENA_STATE_DB'):
            log('  db: GENA_STATE_DB -> db/state.dump')
        return 0

    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    for kind, path in items:
        target = stage / path.relative_to(root)
        if kind == 'dir':
            copy_tree(path, target)
        else:
            copy_file(path, target)

    db_info = None
    if not args.skip_db:
        db_info = dump_state_db(env, stage)

    manifest = {
        'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'source_host': socket.gethostname(),
        'source_root': str(root),
        'version': (root / 'VERSION.txt').read_text(encoding='utf-8', errors='replace').strip()
        if (root / 'VERSION.txt').exists() else '',
        'items': [str(path.relative_to(root)).replace('\\', '/') for _kind, path in items],
        'database': db_info,
        'note': 'Bundle contains secrets (.env). Store and transfer it as a secret.',
    }
    (stage / 'MANIFEST.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )

    make_zip(stage, zip_path)
    digest = sha256(zip_path)
    checksum = zip_path.with_suffix(zip_path.suffix + '.sha256')
    checksum.write_text(f'{digest}  {zip_path.name}\n', encoding='ascii')
    log(f'Done: {zip_path}')
    log(f'Size: {human(zip_path.stat().st_size)}')
    log(f'SHA256: {digest}')
    log(f'Checksum file: {checksum}')
    if not args.keep_stage:
        shutil.rmtree(stage, ignore_errors=True)
    return 0


def ensure_database(pg_tool: str, db: dict[str, str]) -> None:
    child_env = os.environ.copy()
    child_env['PGPASSWORD'] = db['password']
    quoted_db = db['database'].replace("'", "''")
    check = subprocess.run(
        [
            pg_tool,
            '--host', db['host'],
            '--port', db['port'],
            '--username', db['user'],
            '--dbname', 'postgres',
            '--tuples-only',
            '--no-align',
            '--command', f"SELECT 1 FROM pg_database WHERE datname = '{quoted_db}'",
        ],
        env=child_env,
        text=True,
        capture_output=True,
    )
    if check.returncode != 0:
        raise RuntimeError(f'psql check failed: {check.stderr.strip()[:800]}')
    if check.stdout.strip() == '1':
        return
    quoted_ident = '"' + db['database'].replace('"', '""') + '"'
    create = subprocess.run(
        [
            pg_tool,
            '--host', db['host'],
            '--port', db['port'],
            '--username', db['user'],
            '--dbname', 'postgres',
            '--command', f'CREATE DATABASE {quoted_ident}',
        ],
        env=child_env,
        text=True,
        capture_output=True,
    )
    if create.returncode != 0:
        raise RuntimeError(f'CREATE DATABASE failed: {create.stderr.strip()[:800]}')
    log(f'  created database {db["database"]}')


def restore_state_db(dump: Path, url: str) -> None:
    db = parse_db_url(url)
    if not db:
        raise RuntimeError('Cannot parse state database URL')
    psql = find_pg_tool('psql.exe') or find_pg_tool('psql')
    pg_restore = find_pg_tool('pg_restore.exe') or find_pg_tool('pg_restore')
    if not psql or not pg_restore:
        raise RuntimeError('psql/pg_restore not found. Install PostgreSQL client tools.')
    child_env = os.environ.copy()
    child_env['PGPASSWORD'] = db['password']
    log(f'  restore {dump.name} -> {db["database"]}@{db["host"]}:{db["port"]}')
    ensure_database(psql, db)
    ext = subprocess.run(
        [
            psql,
            '--host', db['host'],
            '--port', db['port'],
            '--username', db['user'],
            '--dbname', db['database'],
            '--command', 'CREATE EXTENSION IF NOT EXISTS pg_trgm',
        ],
        env=child_env,
        text=True,
        capture_output=True,
    )
    if ext.returncode != 0:
        log(f'  WARN: pg_trgm extension: {ext.stderr.strip()[:300]}')
    result = subprocess.run(
        [
            pg_restore,
            '--host', db['host'],
            '--port', db['port'],
            '--username', db['user'],
            '--dbname', db['database'],
            '--clean',
            '--if-exists',
            '--no-owner',
            '--no-privileges',
            str(dump),
        ],
        env=child_env,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f'pg_restore failed: {result.stderr.strip()[:1200]}')
    log('  state database restored')


def import_bundle(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle).resolve()
    target = Path(args.target).resolve()
    if not bundle.exists():
        raise SystemExit(f'Bundle not found: {bundle}')
    target.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix='gena-import-'))
    log(f'Extracting to {temp}')
    try:
        with zipfile.ZipFile(bundle) as archive:
            archive.extractall(temp)
        manifest_path = temp / 'MANIFEST.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
        if manifest:
            log(f'Bundle from {manifest.get("source_host")} at {manifest.get("created_at")}')

        env_src = temp / '.env'
        env_dst = target / '.env'
        if env_src.exists():
            if env_dst.exists() and not args.force_env:
                backup = target / f'.env.from-bundle-{datetime.now().strftime("%Y%m%d_%H%M%S")}'
                copy_file(env_src, backup)
                log(f'  existing .env kept; bundle copy saved as {backup.name} (use --force-env to replace)')
            else:
                copy_file(env_src, env_dst)
        for name in ('VERSION.txt',):
            src = temp / name
            if src.exists():
                copy_file(src, target / name)
        for src in sorted(temp.glob(MODEL_GLOB)):
            if src.is_dir():
                copy_tree(src, target / src.name)
        for name in CORE_DIRS:
            src = temp / name
            if src.exists():
                copy_tree(src, target / name)
        for name in OPTIONAL_FILES:
            src = temp / name
            if src.exists():
                copy_file(src, target / name)
        runtime = temp / 'runtime'
        if runtime.exists():
            copy_tree(runtime, target / 'runtime')
        logs = temp / 'logs'
        if logs.exists():
            copy_tree(logs, target / 'logs')

        state_url = args.state_db_url or resolve_db_url(read_env(target / '.env'))
        if args.state_db_url:
            write_env_value(target / '.env', 'GENA_STATE_DB', args.state_db_url)
            host = (parse_db_url(args.state_db_url) or {}).get('host')
            if host and not args.keep_news_db_host:
                write_env_value(target / '.env', 'GENA_DB_HOST', host)
            log('  updated GENA_STATE_DB in .env')

        dump = temp / 'db' / 'state.dump'
        if args.skip_db:
            log('  database restore skipped (--skip-db)')
        elif dump.exists():
            if not state_url:
                log('WARN: no state database URL; restore manually with pg_restore')
            else:
                restore_state_db(dump, state_url)
        else:
            log('WARN: db/state.dump not found in bundle')

        log('')
        log('Next steps:')
        log(f'  1. cd {target}')
        log('  2. py -3.12 -m pip install -r requirements.txt   # or python -m pip ...')
        log('  3. python scripts\\download_ai_detector.py        # only if data\\ai_detector is missing')
        log(f'  4. powershell -ExecutionPolicy Bypass -File {target}\\set_task_password.ps1 -Root "{target}"')
        log('  5. open http://127.0.0.1:5001/health and /app/tg-posts')
        log('')
        log('Review .env: GENA_DB_HOST, REPORT_SHARE_*, SPIDER_SHARE,')
        log('DELIVERY_*, OLLAMA_URL, LLAMA_SERVER_URL, REDIS_URL.')
    finally:
        if not args.keep_temp:
            shutil.rmtree(temp, ignore_errors=True)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='GeNA 2.0 runtime bundle export/import')
    sub = parser.add_subparsers(dest='command', required=True)

    exp = sub.add_parser('export', help='create a runtime bundle on the old server')
    exp.add_argument('--root', default=str(ROOT_DEFAULT), help='GeNA root (default: repository root)')
    exp.add_argument('--out', required=True, help='output directory for the zip')
    exp.add_argument('--include-runtime', action='store_true', help='include runtime/ (delivery/UIML temp files)')
    exp.add_argument('--include-logs', action='store_true', help='include logs/')
    exp.add_argument('--skip-db', action='store_true', help='do not dump PostgreSQL state DB')
    exp.add_argument('--dry-run', action='store_true', help='show what would be copied')
    exp.add_argument('--keep-stage', action='store_true', help='keep the uncompressed staging directory')
    exp.set_defaults(func=export)

    imp = sub.add_parser('import', help='restore a runtime bundle on the new server')
    imp.add_argument('--bundle', required=True, help='path to gena-runtime-*.zip')
    imp.add_argument('--target', required=True, help='GeNA root, e.g. C:\\GeNA2')
    imp.add_argument('--state-db-url', help='new PostgreSQL state DB URL')
    imp.add_argument('--skip-db', action='store_true', help='do not restore PostgreSQL dump')
    imp.add_argument('--force-env', action='store_true', help='overwrite existing .env')
    imp.add_argument('--keep-news-db-host', action='store_true', help='do not update GENA_DB_HOST from state URL')
    imp.add_argument('--keep-temp', action='store_true', help='keep extracted temporary files')
    imp.set_defaults(func=import_bundle)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log('Interrupted')
        sys.exit(130)
    except Exception as exc:
        log(f'ERROR: {exc}')
        sys.exit(1)
