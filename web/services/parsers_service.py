"""
Headless-запуск парсеров новостей (ParserbI) вместо Tkinter GUI gena_db.py.

Контракт парсера: модуль с get_links() и get_resume(link) ->
{caption, text, pubDate, source, url, ...}.

Каждый парсер запускается в отдельном subprocess с жёстким таймаутом
(сайты могут висеть на запросах без таймаута). Результаты пишутся в
PostgreSQL `Texts` с дедупом по (text, sourceid) и CRC, как в gena_db.py.
"""

import ast
import json
import logging
import os
import re
import subprocess
import sys
import zlib
from datetime import datetime, timezone

import psycopg2

from ..config import DB_CONFIG, PARSERS_DIR, PARSER_TIMEOUT_SECONDS
from ..database import ParserRun, ParserSchedule, ParserSource, db
from .text_normalize import normalize_caption, normalize_news_text

log = logging.getLogger(__name__)

# name, относительный путь, тип
REGISTRY = [
    ('Finmarket', 'parserbl_1/Finmarket/Finmarket.py', 'rss'),
    ('Rambler', 'parserbl_1/Rambler/Rambler.py', 'rss'),
    ('RIA', 'parserbl_1/RIA/RIA.py', 'rss'),
    ('RT', 'parserbl_1/RT/RT.py', 'rss'),
    ('Gazeta', 'parserbl_1/Gazeta/Gazeta.py', 'rss'),
    ('Vedomosti', 'parserbl_1/Vedomosti/Vedomosti.py', 'rss'),
    ('RuGazeta', 'parserbl_1/RuGazeta/rugazeta.py', 'rss'),
    ('Komers', 'parserbl_1/Komers/Komers.py', 'rss'),
    ('TASS', 'parserbl_1/TASS/Tass.py', 'rss'),
    ('AiF', 'parserbl_1/AiF/AiF.py', 'rss'),
    ('NTV', 'parserbl_1/NTV/NTV.py', 'rss'),
    ('1TV', 'parserbl_1/1TV/1TV.py', 'rss'),
    ('Fontanka', 'parserbl_1/Fontanka/Fontanka.py', 'rss'),
    ('MK', 'parserbl_1/MK/MK.py', 'rss'),
    ('Life', 'parserbl_1/Life/Life.py', 'rss'),
    ('Pravda', 'parserbl_1/Pravda/Pravda.py', 'rss'),
    ('NG', 'parserbl_1/NG/NG.py', 'rss'),
    ('SVPress', 'parserbl_1/SVPress/SVPress.py', 'rss'),
    ('Tsargrad', 'parserbl_1/Tsargrad/Tsargrad.py', 'rss'),
    ('Interfax', 'parserbl_2/Interfax/interfax.py', 'rss'),
    ('MailRu', 'parserbl_2/MailRu/MailRu.py', 'html'),
    ('MejLife', 'parserbl_2/MejLife/MejLife.py', 'rss'),
    ('RBK', 'parserbl_2/RBK/rbk.py', 'rss'),
    ('Regnum', 'parserbl_2/Regnum/regnum.py', 'rss'),
    ('Eadaily', 'parserbl_2/Eadaily/eadaily.py', 'rss'),
    ('Izvestia', 'parserbl_2/Izvestia/izvestia.py', 'rss'),
    ('Lenta', 'parserbl_3/Lenta/Lenta.py', 'rss'),
    ('Vesti', 'parserbl_3/Vesti/Vesti.py', 'rss'),
    ('RenTV', 'parserbl_3/RenTV/RenTV.py', 'rss'),
    ('NovayaGazeta', 'parserbl_3/NovayaGazeta/NovayaGazeta.py', 'rss'),
    ('Banki', 'parserbl_2/Banki/Banki.py', 'rss'),
    ('Government', 'parserbl_2/Government/Government.py', 'rss'),
    ('Kremlin', 'parserbl_2/Kremlin/Kremlin.py', 'html'),
    ('Zvezda', 'parserbl_2/Zvezda/Zvezda.py', 'rss'),
    ('CNews', 'parserbl_2/CNews/CNews.py', 'rss'),
    ('3DNews', 'parserbl_2/3DNews/3DNews.py', 'rss'),
    ('Mos', 'parserbl_2/Mos/Mos.py', 'rss'),
    ('URA', 'parserbl_2/URA/URA.py', 'rss'),
    ('Ridus', 'parserbl_2/Ridus/Ridus.py', 'rss'),
    ('BFM', 'parserbl_3/BFM/BFM.py', 'rss'),
    ('DP', 'parserbl_3/DP/DP.py', 'rss'),
    ('VC', 'parserbl_3/VC/VC.py', 'rss'),
]

_RUNNER = r'''
import importlib.util, json, os, sys

import requests

_http_timeout = float(os.environ.get('PARSER_HTTP_TIMEOUT', '25'))
_original_request = requests.Session.request

def _request_with_timeout(self, method, url, **kwargs):
    if kwargs.get('timeout') is None:
        kwargs['timeout'] = _http_timeout
    return _original_request(self, method, url, **kwargs)

requests.Session.request = _request_with_timeout

path = sys.argv[1]
real_stdout = sys.stdout
sys.stdout = sys.stderr  # print'ы парсеров не должны ломать JSON
spec = importlib.util.spec_from_file_location("parser_mod", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
out = []
if hasattr(module, "get_links") and hasattr(module, "get_resume"):
    for link in module.get_links():
        resume = module.get_resume(link)
        if resume:
            out.append(resume)
sys.stdout = real_stdout
print(json.dumps(out, ensure_ascii=False))
'''


def discover_registry():
    """Найти все парсеры в PARSERS_DIR/*/*/*.py с get_links/get_resume."""
    root = os.path.abspath(PARSERS_DIR)
    if not os.path.isdir(root):
        return []
    found = []
    for dirpath, _, files in os.walk(root):
        if os.sep + 'parserbl_' not in dirpath + os.sep:
            continue
        for filename in files:
            if not filename.endswith('.py') or filename.lower().startswith('check'):
                continue
            full = os.path.join(dirpath, filename)
            try:
                text = open(full, encoding='utf-8', errors='replace').read()
                tree = ast.parse(text)
            except (OSError, SyntaxError):
                continue
            funcs = {
                node.name for node in tree.body if isinstance(node, ast.FunctionDef)
            }
            if not {'get_links', 'get_resume'} <= funcs:
                continue
            lowered = text.lower()
            if 'selenium' in lowered or 'webdriver' in lowered:
                kind = 'selenium'
            elif 'bs4' in lowered or 'beautifulsoup' in lowered or 'requests' in lowered:
                kind = 'html'
            else:
                kind = 'rss'
            rel = os.path.relpath(full, root).replace('\\', '/')
            found.append((os.path.splitext(filename)[0], rel, kind))
    return sorted(found, key=lambda item: item[1].lower())


def _add_missing_sources():
    discovered = discover_registry()
    known = {
        (source.path or '').replace('\\', '/').lower(): source
        for source in ParserSource.query.all()
    }
    added = 0
    changed = 0
    for name, path, kind in discovered:
        key = path.lower()
        source = known.get(key)
        if source is None:
            db.session.add(ParserSource(
                name=name, path=path, kind=kind, enabled=False,
                interval_min=60, schedule_times='',
            ))
            added += 1
        elif source.kind != kind:
            source.kind = kind
            changed += 1
    if added or changed:
        db.session.commit()
    return added


def seed_sources():
    if ParserSource.query.count() > 0:
        _add_missing_sources()
        _ensure_schedules()
        return 0
    registry = discover_registry() or REGISTRY
    created = 0
    for name, path, kind in registry:
        db.session.add(ParserSource(
            name=name, path=path, kind=kind, enabled=True,
            schedule_times='',
        ))
        created += 1
    db.session.commit()
    _ensure_schedules(default_times='12:00,15:00,18:00')
    return created


def _config_schedule():
    """Расписание из config.ini [Schedule]: {относительный путь: [времена]}."""
    import configparser
    config_path = os.path.join(PARSERS_DIR, 'config.ini')
    if not os.path.exists(config_path):
        return {}
    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')
    raw = parser.get('Schedule', 'items', fallback='')
    schedule = {}
    for line in raw.replace('\t', '\n').splitlines():
        line = line.strip()
        if ' - ' not in line:
            continue
        path_part, time_part = line.rsplit(' - ', 1)
        time_part = time_part.strip()
        if not re.fullmatch(r'\d{2}:\d{2}', time_part):
            continue
        normalized = path_part.replace('\\', '/').lower()
        match = re.search(r'(parserbl_[123]/[^/]+/[^/]+\.py)$', normalized)
        if not match:
            continue
        schedule.setdefault(match.group(1), set()).add(time_part)
    return {key: sorted(values) for key, values in schedule.items()}


def set_schedules(source, times):
    """Заменить временные слоты источника; обновить schedule_times."""
    clean = sorted({t for t in times if re.fullmatch(r'\d{2}:\d{2}', t or '')})
    source.schedules = []
    db.session.flush()
    for value in clean:
        source.schedules.append(ParserSchedule(time=value, enabled=True))
    source.schedule_times = ','.join(clean)
    db.session.flush()
    return clean


def _ensure_schedules(default_times=''):
    """Заполнить parser_schedules для источников, у которых ещё нет слотов."""
    config = _config_schedule()
    for source in ParserSource.query.all():
        if source.schedules:
            continue
        key = source.path.replace('\\', '/').lower()
        times = config.get(key) or _parse_times(source.schedule_times)
        if not times and default_times:
            times = _parse_times(default_times)
        if times:
            set_schedules(source, times)
    db.session.commit()


def _apply_config_schedule():
    """Совместимость: заполнить слоты из config.ini/строки, не трогая правки."""
    _ensure_schedules()
    return 0


def _parse_times(value):
    result = []
    for part in (value or '').replace(' ', '').split(','):
        if re.fullmatch(r'\d{2}:\d{2}', part):
            result.append(part)
    return sorted(set(result))


def due_sources(now=None, limit=None):
    """Источники, которым пора запускаться: время из schedule_times или интервал.

    last_run_at хранится в UTC, а слоты расписания заданы локальным временем.
    Сравниваем слот, приведённый к UTC, иначе источник, отработавший в 10:36 UTC,
    выглядит «не запускавшимся» для слота 12:00 и крутится каждые 5 минут.
    """
    now = now or datetime.now()
    if now.tzinfo is None:
        local_now = now
        local_tz = datetime.now().astimezone().tzinfo
    else:
        local_tz = now.tzinfo
        local_now = now.astimezone(local_tz).replace(tzinfo=None)
    now_utc = datetime.utcnow()

    try:
        grace_hours = float(os.environ.get('PARSER_GRACE_MINUTES', '60')) / 60
    except ValueError:
        grace_hours = 1.0
    due = []
    for source in ParserSource.query.filter_by(enabled=True).all():
        times = sorted(s.time for s in source.schedules if s.enabled)
        if not times:
            times = _parse_times(source.schedule_times)
        if times:
            for value in times:
                try:
                    hh, mm = map(int, value.split(':'))
                    scheduled = local_now.replace(
                        hour=hh, minute=mm, second=0, microsecond=0,
                    )
                except ValueError:
                    continue
                if local_now < scheduled:
                    continue
                if (local_now - scheduled).total_seconds() > grace_hours * 3600:
                    continue
                scheduled_utc = (
                    scheduled.replace(tzinfo=local_tz)
                    .astimezone(timezone.utc)
                    .replace(tzinfo=None)
                )
                if source.last_run_at and source.last_run_at >= scheduled_utc:
                    continue
                due.append(source)
                break
        else:
            if source.last_run_at is None:
                due.append(source)
                continue
            elapsed = (now_utc - source.last_run_at).total_seconds() / 60
            if elapsed >= (source.interval_min or 60):
                due.append(source)
    return due[:limit] if limit else due


def _crc(value):
    return zlib.crc32(str(value).encode('utf-8'))


def _collect_resumes(path, timeout):
    child_env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    proc = subprocess.run(
        [sys.executable, '-c', _RUNNER, path],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=timeout, env=child_env,
    )
    log_text = (proc.stderr or '')[-20000:]
    if proc.returncode != 0:
        raise RuntimeError(
            (proc.stderr or 'parser failed')[-300:] + '\n' + log_text[-3000:]
        )
    return json.loads(proc.stdout or '[]'), log_text


def _insert_resume(cur, resume):
    try:
        # Чиним кракозябры до дедупа и записи в PostgreSQL.
        resume = dict(resume)
        resume['caption'] = normalize_caption(resume.get('caption'))
        if 'text' in resume:
            resume['text'] = normalize_news_text(resume.get('text'))
        pub = None
        if resume.get('pubDate'):
            try:
                pub = datetime.strptime(resume['pubDate'], '%d.%m.%Y %H:%M')
            except ValueError:
                pub = None
        # Дедуп через индекс idx_pdate (PDate), иначе был бы полный скан 2 млн строк.
        if pub is not None:
            cur.execute(
                'SELECT 1 FROM "texts" WHERE "PDate"=%s AND sourceid=%s AND caption=%s LIMIT 1',
                (pub, resume['source'], resume.get('caption')),
            )
            if cur.fetchone():
                return 'duplicate'
        importance = resume.get('Importance')
        cur.execute(
            """
            INSERT INTO "texts"
              ("LoadDate","PDate",sourceid,"AuthorID",importance,"FileName",
               "LanguageID",crc,crc1,crc2,caption,"Text")
            VALUES (NOW(),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                pub, resume['source'], resume.get('AuthorID'),
                str(importance) if importance is not None else None,
                resume.get('FileName'), resume.get('LanguageID', 1),
                _crc(resume.get('text', '')),
                _crc(resume.get('caption', '')) if 'caption' in resume else None,
                _crc(resume.get('text_part', '')) if 'text_part' in resume else None,
                resume.get('caption'), resume.get('text'),
            ),
        )
        return 'added'
    except psycopg2.IntegrityError:
        return 'duplicate'
    except Exception as exc:
        log.warning('insert error: %s', exc)
        return 'error'


def run_source(source, reporter=None):
    run = ParserRun(source_id=source.id, status='running')
    db.session.add(run)
    db.session.commit()

    path = os.path.join(PARSERS_DIR, source.path)
    added = duplicates = 0
    error = None
    started = datetime.utcnow()
    log_lines = [f'[{started:%Y-%m-%d %H:%M:%S}] {source.name}: старт', f'path: {source.path}']
    try:
        if not os.path.exists(path):
            raise RuntimeError(f'файл не найден: {source.path}')
        resumes, parser_log = _collect_resumes(path, PARSER_TIMEOUT_SECONDS)
        log_lines.append(f'собрано записей: {len(resumes)}')
        if parser_log.strip():
            log_lines.append('--- вывод парсера ---')
            log_lines.append(parser_log.strip())
        if not resumes and any(
            marker in parser_log.lower()
            for marker in ('error', 'traceback', 'timeout', 'exception')
        ):
            error = 'парсер завершился с ошибкой (0 записей)'
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        try:
            for resume in resumes:
                status = _insert_resume(cur, resume)
                conn.commit()
                if status == 'added':
                    added += 1
                elif status == 'duplicate':
                    duplicates += 1
                else:
                    log_lines.append(
                        f"ошибка вставки: {resume.get('caption', '')[:120]}"
                    )
        finally:
            cur.close()
            conn.close()
    except subprocess.TimeoutExpired:
        error = f'таймаут {PARSER_TIMEOUT_SECONDS}с'
        log_lines.append(error)
    except Exception as exc:
        error = str(exc)[:500]
        log_lines.append(f'ошибка: {error}')

    finished = datetime.utcnow()
    log_lines.append(
        f'[{finished:%Y-%m-%d %H:%M:%S}] готово: добавлено {added}, '
        f'дублей {duplicates}, ошибка: {error or "нет"}'
    )
    run.finished_at = finished
    run.added = added
    run.duplicates = duplicates
    run.error = error
    run.status = 'error' if error else 'success'
    run.log = '\n'.join(log_lines)[-30000:]

    source.last_run_at = datetime.utcnow()
    source.last_status = run.status
    source.last_added = added
    source.last_error = error
    db.session.commit()
    return run.to_dict()


def run_sources(sources, reporter=None, activity_callback=None):
    totals = {'sources': len(sources), 'added': 0, 'duplicates': 0, 'errors': 0}
    for index, source in enumerate(sources):
        if reporter:
            reporter.update(
                int(index / max(len(sources), 1) * 100),
                f'{source.name} ({index + 1}/{len(sources)})',
            )
        if activity_callback:
            activity_callback()
        run = run_source(source)
        if activity_callback:
            activity_callback()
        totals['added'] += run['added']
        totals['duplicates'] += run['duplicates']
        if run['status'] == 'error':
            totals['errors'] += 1
    return totals


def run_all(reporter=None, only_enabled=True, activity_callback=None):
    query = ParserSource.query
    if only_enabled:
        query = query.filter_by(enabled=True)
    sources = query.order_by(ParserSource.name).all()
    return run_sources(sources, reporter, activity_callback=activity_callback)


def add_source(name, path, kind='rss', interval_min=60, times=None):
    """Добавить источник с проверкой пути внутри PARSERS_DIR."""
    normalized = path.replace('\\', '/').strip().lstrip('/')
    if not normalized:
        raise ValueError('Укажите путь к файлу парсера')
    full_path = os.path.abspath(os.path.join(PARSERS_DIR, normalized))
    root = os.path.abspath(PARSERS_DIR)
    if not full_path.startswith(root + os.sep) or full_path == root:
        raise ValueError('Путь должен быть внутри PARSERS_DIR')
    if not os.path.exists(full_path):
        raise ValueError(f'Файл не найден: {normalized}')
    if ParserSource.query.filter_by(path=normalized).first():
        raise ValueError('Такой источник уже есть')
    source = ParserSource(
        name=name.strip() or os.path.basename(normalized),
        path=normalized,
        kind=kind or 'rss',
        enabled=True,
        interval_min=max(5, int(interval_min or 60)),
        schedule_times='',
    )
    db.session.add(source)
    db.session.commit()
    if times is not None:
        set_schedules(source, times)
    db.session.commit()
    return source


def delete_source(source):
    ParserRun.query.filter_by(source_id=source.id).delete()
    source.schedules = []
    db.session.delete(source)
    db.session.commit()


def cleanup_duplicates():
    """Удалить дубликаты по caption (как в оригинальном gena_db.py)."""
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    try:
        cur.execute(
            """
            DELETE FROM "texts"
            WHERE "ID" IN (
              SELECT sub."ID" FROM (
                SELECT "ID", ROW_NUMBER() OVER (
                  PARTITION BY caption ORDER BY "LoadDate" ASC
                ) AS row_num
                FROM "texts"
              ) AS sub
              WHERE sub.row_num > 1
            )
            """
        )
        deleted = cur.rowcount
        conn.commit()
        return deleted
    finally:
        cur.close()
        conn.close()


def news_stats():
    """Количество новостей за текущие сутки (по дате публикации)."""
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        cur.execute("""
            SELECT count(*)
            FROM "texts"
            WHERE "PDate" >= date_trunc('day', now())
              AND "PDate" < date_trunc('day', now()) + interval '1 day'
        """)
        today = cur.fetchone()[0]
        cur.close()
        conn.close()
        return {'ok': True, 'today': int(today), 'error': ''}
    except Exception as exc:
        return {'ok': False, 'today': 0, 'error': str(exc)[:300]}


def db_status():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        cur.execute('SELECT current_database(), current_user')
        database, user = cur.fetchone()
        cur.close()
        conn.close()
        return {
            'ok': True,
            'host': DB_CONFIG['host'],
            'database': database,
            'user': user,
            'error': '',
        }
    except Exception as exc:
        return {
            'ok': False,
            'host': DB_CONFIG.get('host'),
            'database': DB_CONFIG.get('database'),
            'user': DB_CONFIG.get('user'),
            'error': str(exc)[:300],
        }
