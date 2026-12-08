"""Выгрузка сайтовых новостей GeNA в Spider в формате .uiml.

Схема партии:
    <UIML_EXPORT_DIR>/<YYYYMMDD_HHMMSS>/defiled/gena/<uuid>.uiml
    <UIML_EXPORT_DIR>/<YYYYMMDD_HHMMSS>/<YYYYMMDD_HHMMSS>.zip
    \\\\192.168.11.250\\Spider\\<YYYYMMDD_HHMMSS>.zip

Внутри zip лежит папка defiled/gena с файлами .uiml.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import shutil
import threading
import traceback
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

from ..config import (
    DB_CONFIG,
    REDIS_URL,
    SOURCE_MAPPING,
    SPIDER_SHARE,
    UIML_AUTO,
    UIML_EXPORT_DIR,
    UIML_EXPORT_KEEP_DAYS,
    UIML_EXPORT_MAX_NEWS,
    UIML_EXPORT_QUIET_MINUTES,
    UIML_EXPORT_WINDOW_HOURS,
    UIML_SOURCE_MODE,
)
from ..database import UimlExportBatch, UimlExportItem, db
from .text_normalize import (
    has_bad_encoding, normalize_caption, normalize_news_text,
)

log = logging.getLogger(__name__)

_EXPORT_LOCK = threading.Lock()
_LOCAL_STATE = {'active': 0, 'last': None, 'claimed': False}
_LOCAL_LOCK = threading.Lock()
_PENDING_CACHE = {'at': None, 'value': 0}


# ─── Время ──────────────────────────────────────────────────────

def _local_now() -> datetime:
    return datetime.now().astimezone()


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _as_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone()


def _format_local(value: datetime | None) -> str:
    value = _as_local(value)
    return value.strftime('%H:%M:%S %d.%m.%Y') if value else ''


def _format_utc(value: datetime | None) -> str:
    value = _as_local(value)
    if value is None:
        return ''
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f') + '0Z'


# ─── Redis / активность парсеров ────────────────────────────────

def _redis():
    if not REDIS_URL:
        return None
    try:
        import redis
        return redis.Redis.from_url(REDIS_URL, decode_responses=True)
    except Exception:
        log.warning('UIML: Redis недоступен', exc_info=True)
        return None


def _touch_activity(delta: int = 0):
    now = _local_now()
    client = _redis()
    if client is not None:
        try:
            if delta:
                key = 'gena:uiml:parser_active'
                current = client.incrby(key, delta)
                if current < 0:
                    client.set(key, 0)
                # Если worker упал, счётчик сам «протухнет» через 30 минут.
                client.expire(key, 1800)
            client.set('gena:uiml:parser_last_activity', now.isoformat())
            return
        except Exception:
            log.warning('UIML: не удалось обновить активность в Redis', exc_info=True)
    with _LOCAL_LOCK:
        _LOCAL_STATE['active'] = max(0, _LOCAL_STATE['active'] + delta)
        _LOCAL_STATE['last'] = now


def reset_parser_activity():
    """Сбросить счётчик после рестарта worker, чтобы не ждать 30 минут."""
    now = _local_now()
    client = _redis()
    if client is not None:
        try:
            client.set('gena:uiml:parser_active', 0)
            client.set('gena:uiml:parser_last_activity', now.isoformat())
            return
        except Exception:
            log.warning('UIML: не удалось сбросить активность в Redis', exc_info=True)
    with _LOCAL_LOCK:
        _LOCAL_STATE['active'] = 0
        _LOCAL_STATE['last'] = now


def mark_parser_started():
    _touch_activity(1)


def mark_parser_finished():
    _touch_activity(-1)


def mark_parser_activity():
    _touch_activity(0)


def parser_active() -> int:
    client = _redis()
    if client is not None:
        try:
            return max(0, int(client.get('gena:uiml:parser_active') or 0))
        except Exception:
            pass
    with _LOCAL_LOCK:
        return max(0, int(_LOCAL_STATE['active'] or 0))


def last_parser_activity() -> datetime | None:
    client = _redis()
    if client is not None:
        try:
            raw = client.get('gena:uiml:parser_last_activity')
            if raw:
                return datetime.fromisoformat(raw)
        except Exception:
            pass
    with _LOCAL_LOCK:
        return _LOCAL_STATE['last']


def claim_auto() -> bool:
    """Атомарно занять право на одну автоматическую выгрузку."""
    client = _redis()
    if client is not None:
        try:
            return bool(client.set(
                'gena:uiml:auto_claimed', '1', nx=True,
                ex=max(900, UIML_EXPORT_QUIET_MINUTES * 60),
            ))
        except Exception:
            log.warning('UIML: не удалось занять auto-claim', exc_info=True)
    with _LOCAL_LOCK:
        if _LOCAL_STATE['claimed']:
            return False
        _LOCAL_STATE['claimed'] = True
        return True


def release_auto():
    client = _redis()
    if client is not None:
        try:
            client.delete('gena:uiml:auto_claimed')
            return
        except Exception:
            pass
    with _LOCAL_LOCK:
        _LOCAL_STATE['claimed'] = False


# ─── Новости ────────────────────────────────────────────────────

def _source_name(source_id) -> str:
    return SOURCE_MAPPING.get(source_id, str(source_id or ''))


def _fetch_news(since: datetime, until: datetime, limit: int) -> list[dict]:
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            '''
            SELECT "ID", "caption", "Text", "PDate", "LoadDate", "sourceid"
            FROM "texts"
            WHERE "LoadDate" >= %s AND "LoadDate" <= %s
              AND "sourceid" NOT IN (61, 62, 63, 64)
            ORDER BY "LoadDate" ASC, "ID" ASC
            LIMIT %s
            ''',
            (since, until, limit),
        )
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def _fetch_news_ids(since: datetime, until: datetime, limit: int) -> list[int]:
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        cur = conn.cursor()
        cur.execute(
            '''
            SELECT "ID" FROM "texts"
            WHERE "LoadDate" >= %s AND "LoadDate" <= %s
              AND "sourceid" NOT IN (61, 62, 63, 64)
            ORDER BY "LoadDate" ASC, "ID" ASC
            LIMIT %s
            ''',
            (since, until, limit),
        )
        return [int(row[0]) for row in cur.fetchall()]
    finally:
        conn.close()


def _exported_ids(since: datetime | None = None) -> set[int]:
    query = UimlExportItem.query
    if since is not None:
        if since.tzinfo is not None:
            since = since.astimezone(timezone.utc).replace(tzinfo=None)
        query = query.filter(UimlExportItem.created_at >= since)
    return {int(row.text_id) for row in query.all()}


def pending_count() -> int:
    cached_at = _PENDING_CACHE['at']
    now = _local_now()
    if cached_at and (now - cached_at).total_seconds() < 20:
        return int(_PENDING_CACHE['value'])
    since = now - timedelta(hours=UIML_EXPORT_WINDOW_HOURS)
    ids = _fetch_news_ids(since, now, max(UIML_EXPORT_MAX_NEWS * 2, 5000))
    exported = _exported_ids(since - timedelta(days=2))
    value = sum(1 for text_id in ids if text_id not in exported)
    _PENDING_CACHE['at'] = now
    _PENDING_CACHE['value'] = value
    return value


def _invalidate_pending_cache():
    _PENDING_CACHE['at'] = None
    _PENDING_CACHE['value'] = 0


def _running_batch() -> UimlExportBatch | None:
    row = (
        UimlExportBatch.query
        .filter_by(status='running')
        .order_by(UimlExportBatch.id.desc())
        .first()
    )
    if row is None:
        return None
    started = _as_local(row.started_at)
    if started and (_local_now() - started).total_seconds() > 7200:
        row.status = 'error'
        row.error = 'Зависшая партия: больше 2 часов без завершения'
        row.finished_at = datetime.utcnow()
        db.session.commit()
        return None
    return row


# ─── .uiml ─────────────────────────────────────────────────────

def _attr(value) -> str:
    return html.escape(str(value or ''), quote=True)


def _xml_text(value) -> str:
    text = str(value or '')
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return text.replace('\n', '&#13;&#10;')


def build_uiml_document(
    text_id: int,
    title: str,
    text: str,
    source_name: str,
    pdate: datetime | None,
    loaddate: datetime | None,
    identifier: str | None = None,
) -> bytes:
    """Собрать .uiml как UTF-16LE с BOM.

    MetaData не добавляем: по договорённости принимающей стороне она не нужна.
    Source — реальный источник: при фиксированном "gena" Spider создаёт один
    source на все новости и в Обозревателе показывает его имя (Mail.ru).
    UIML_SOURCE_MODE=gena возвращает старое поведение, если принимающая
    сторона требует фиксированный код.
    """
    identifier = identifier or f'urn:gena:{text_id}'
    pdate = pdate or loaddate or _local_now()
    loaddate = loaddate or pdate
    source_value = 'gena' if UIML_SOURCE_MODE == 'gena' else source_name

    lines = [
        '<?xml version="1.0" encoding="utf-16"?>',
        '<Document>',
        f'    <Identifier Value="{_attr(identifier)}" />',
        f'    <Title Value="{_attr(title)}" />',
        '    <Author Value="" />',
        f'    <Source Value="{_attr(source_value)}" />',
        f'    <SourceExternalName Value="{_attr(source_name)}" />',
        f'    <CreateDate Value="{_attr(_format_local(pdate))}" '
        f'ValueUtc="{_attr(_format_utc(pdate))}" />',
        '    <Format Value=".html" />',
        f'    <LoadDate Value="{_attr(_format_local(loaddate))}" '
        f'ValueUtc="{_attr(_format_utc(loaddate))}" />',
        '    <TextLanguage Value="ru" />',
        '    <TextCharacterSet Value="Cyrillic" />',
        '    <Attributes>',
        f'        <Attribute Code="Ссылка" StringValue="{_attr(identifier)}" '
        'SourceType="Auto" Source="" />',
        f'        <Attribute Code="Реальный источник" StringValue="{_attr(source_name)}" '
        'SourceType="Auto" Source="" />',
        f'        <Attribute Code="ID новости GeNA" StringValue="{text_id}" '
        'SourceType="Auto" Source="" />',
        '    </Attributes>',
        f'    <Text Value="{_xml_text(text)}" />',
        '    <Classifiers />',
        '</Document>',
    ]
    payload = ('\r\n'.join(lines) + '\r\n').encode('utf-16')
    return payload


def _write_uiml(path: Path, row: dict) -> tuple[str, str, bool]:
    original_title = str(row.get('caption') or '')
    original_text = str(row.get('Text') or '')
    title = normalize_caption(original_title)
    text = normalize_news_text(original_text)
    if not title:
        title = normalize_caption(text[:160]) or 'Без заголовка'
    source_name = _source_name(row.get('sourceid'))
    payload = build_uiml_document(
        text_id=int(row['ID']),
        title=title,
        text=text,
        source_name=source_name,
        pdate=row.get('PDate'),
        loaddate=row.get('LoadDate'),
    )
    path.write_bytes(payload)
    fixed = (
        (has_bad_encoding(original_title) and title != original_title)
        or (has_bad_encoding(original_text) and text != original_text)
    )
    return title, source_name, fixed


# ─── Партия ────────────────────────────────────────────────────

def _make_batch_key() -> str:
    """YYYYMMDD_HHMMSS, гарантированно уникальный."""
    for _ in range(10):
        key = datetime.now().strftime('%Y%m%d_%H%M%S')
        if not UimlExportBatch.query.filter_by(batch_key=key).first():
            return key
        threading.Event().wait(1)
    return datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:4]


def _zip_batch(batch_dir: Path, defiled_dir: Path, batch_key: str) -> Path:
    zip_path = batch_dir / f'{batch_key}.zip'
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(defiled_dir.rglob('*.uiml')):
            arcname = Path('defiled') / path.relative_to(defiled_dir)
            archive.write(path, arcname=str(arcname).replace('\\', '/'))
    return zip_path


def _copy_to_spider(zip_path: Path, zip_name: str) -> Path:
    remote_dir = Path(SPIDER_SHARE)
    if not remote_dir.is_dir():
        raise RuntimeError(f'Каталог Spider недоступен: {SPIDER_SHARE}')
    remote_path = remote_dir / zip_name
    tmp_path = remote_dir / f'.{zip_name}.tmp'
    shutil.copy2(zip_path, tmp_path)
    os.replace(tmp_path, remote_path)
    if not remote_path.exists() or remote_path.stat().st_size != zip_path.stat().st_size:
        raise RuntimeError(f'Не удалось проверить zip на Spider: {remote_path}')
    return remote_path


def _cleanup_old_batches(keep_days: int | None = None):
    keep_days = keep_days if keep_days is not None else UIML_EXPORT_KEEP_DAYS
    if keep_days <= 0:
        return
    root = Path(UIML_EXPORT_DIR)
    if not root.is_dir():
        return
    cutoff = _local_now() - timedelta(days=keep_days)
    for path in root.iterdir():
        if not path.is_dir():
            continue
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=_local_tz())
        except OSError:
            continue
        if mtime < cutoff:
            try:
                shutil.rmtree(path)
            except OSError:
                log.warning('UIML: не удалось удалить старую партию %s', path)


def export_batch(trigger='manual', user_id=None, progress_callback=None) -> dict:
    """Собрать и отправить одну партию. Возвращает статус и запись партии."""
    progress = progress_callback or (lambda pct, message: None)
    trigger = 'auto' if trigger == 'auto' else 'manual'

    if not _EXPORT_LOCK.acquire(blocking=False):
        return {'status': 'busy', 'error': 'Выгрузка уже выполняется'}

    batch = None
    try:
        running = _running_batch()
        if running is not None:
            return {
                'status': 'busy',
                'error': 'Выгрузка уже выполняется',
                'batch': running.to_dict(),
            }

        now = _local_now()
        since = now - timedelta(hours=UIML_EXPORT_WINDOW_HOURS)
        progress(2, 'UIML: сбор новых новостей')
        exported = _exported_ids(since - timedelta(days=2))
        rows = _fetch_news(since, now, UIML_EXPORT_MAX_NEWS + len(exported))
        rows = [row for row in rows if int(row['ID']) not in exported]
        rows = rows[:UIML_EXPORT_MAX_NEWS]

        if not rows:
            if trigger == 'manual':
                batch = UimlExportBatch(
                    batch_key=_make_batch_key(),
                    trigger=trigger,
                    status='empty',
                    news_count=0,
                    window_start=since.astimezone(timezone.utc).replace(tzinfo=None),
                    window_end=now.astimezone(timezone.utc).replace(tzinfo=None),
                    finished_at=datetime.utcnow(),
                    created_by=user_id,
                    error='Новых сайтовых новостей за окно нет',
                )
                db.session.add(batch)
                db.session.commit()
                return {'status': 'empty', 'batch': batch.to_dict(True)}
            return {'status': 'empty', 'error': 'Новых новостей нет'}

        batch_key = _make_batch_key()
        batch_dir = Path(UIML_EXPORT_DIR) / batch_key
        defiled_dir = batch_dir / 'defiled'
        gena_dir = defiled_dir / 'gena'
        gena_dir.mkdir(parents=True, exist_ok=True)

        batch = UimlExportBatch(
            batch_key=batch_key,
            trigger=trigger,
            status='running',
            news_count=0,
            window_start=since.astimezone(timezone.utc).replace(tzinfo=None),
            window_end=now.astimezone(timezone.utc).replace(tzinfo=None),
            started_at=datetime.utcnow(),
            created_by=user_id,
        )
        db.session.add(batch)
        db.session.commit()

        exported_count = 0
        error_count = 0
        encoding_fixed = 0
        errors = []
        created_items = []

        for index, row in enumerate(rows):
            pct = 8 + int(index / max(len(rows), 1) * 72)
            progress(pct, f'UIML: {index + 1}/{len(rows)}')
            file_name = f'{uuid.uuid4()}.uiml'
            path = gena_dir / file_name
            try:
                title, source_name, fixed = _write_uiml(path, row)
                item = UimlExportItem(
                    batch_id=batch.id,
                    text_id=int(row['ID']),
                    file_name=file_name,
                    title=title,
                    source_name=source_name,
                    status='exported',
                )
                db.session.add(item)
                created_items.append(item)
                exported_count += 1
                if fixed:
                    encoding_fixed += 1
            except Exception as exc:
                error_count += 1
                errors.append(f'ID {row.get("ID")}: {exc}')
                log.warning('UIML: ошибка файла ID %s: %s', row.get('ID'), exc)

        if exported_count == 0:
            raise RuntimeError('Не удалось сформировать ни одного .uiml: ' + '; '.join(errors[:3]))

        progress(84, 'UIML: упаковка zip')
        zip_path = _zip_batch(batch_dir, defiled_dir, batch_key)
        zip_name = zip_path.name
        zip_size = zip_path.stat().st_size

        progress(92, 'UIML: копирование на Spider')
        remote_path = _copy_to_spider(zip_path, zip_name)

        # Фиксируем элементы и партию одной транзакцией только после отправки.
        batch.status = 'partial' if error_count else 'success'
        batch.news_count = exported_count
        batch.error_count = error_count
        batch.encoding_fixed = encoding_fixed
        batch.zip_name = zip_name
        batch.zip_path = str(zip_path)
        batch.remote_path = str(remote_path)
        batch.zip_size = zip_size
        batch.finished_at = datetime.utcnow()
        batch.error = '; '.join(errors[:5])
        batch.details = json.dumps({
            'requested': len(rows),
            'errors': errors[:20],
            'remote': str(remote_path),
        }, ensure_ascii=False)
        db.session.commit()
        _invalidate_pending_cache()
        _cleanup_old_batches()
        progress(100, f'UIML: отправлено {exported_count} новостей')
        return {'status': batch.status, 'batch': batch.to_dict(True)}

    except Exception as exc:
        traceback.print_exc()
        db.session.rollback()
        if batch is not None:
            try:
                row = db.session.get(UimlExportBatch, batch.id)
                if row is not None:
                    row.status = 'error'
                    row.error = str(exc)[:2000]
                    row.finished_at = datetime.utcnow()
                    db.session.commit()
                    batch = row
            except Exception:
                db.session.rollback()
        return {
            'status': 'error',
            'error': str(exc),
            'batch': batch.to_dict(True) if batch is not None else None,
        }
    finally:
        _EXPORT_LOCK.release()
        if trigger == 'auto':
            release_auto()


def cycle_due(now: datetime | None = None) -> bool:
    """Пора ли делать автоматическую выгрузку после цикла парсеров."""
    if not UIML_AUTO:
        return False
    if now is None:
        now = _local_now()
    elif now.tzinfo is None:
        now = now.replace(tzinfo=_local_tz())
    else:
        now = now.astimezone()
    if _running_batch() is not None:
        return False
    if parser_active() > 0:
        return False
    last = _as_local(last_parser_activity())
    if last is None:
        return False
    if (now - last).total_seconds() < UIML_EXPORT_QUIET_MINUTES * 60:
        return False
    if pending_count() <= 0:
        return False
    last_auto = (
        UimlExportBatch.query
        .filter_by(trigger='auto')
        .order_by(UimlExportBatch.id.desc())
        .first()
    )
    finished = _as_local(last_auto.finished_at) if last_auto else None
    if finished and (now - finished).total_seconds() < 300:
        return False
    return True


# ─── Состояние для UI ──────────────────────────────────────────

def overview(is_admin=False) -> dict:
    last = UimlExportBatch.query.order_by(UimlExportBatch.id.desc()).first()
    batches = (
        UimlExportBatch.query
        .order_by(UimlExportBatch.id.desc())
        .limit(20)
        .all()
    )
    last_dict = last.to_dict(include_items=True) if last else None
    total = UimlExportItem.query.count()
    running = _running_batch()
    share_available = Path(SPIDER_SHARE).is_dir()
    last_activity = last_parser_activity()
    return {
        'ok': True,
        'is_admin': bool(is_admin),
        'enabled': bool(UIML_AUTO),
        'share': SPIDER_SHARE,
        'share_available': share_available,
        'staging_dir': UIML_EXPORT_DIR,
        'window_hours': UIML_EXPORT_WINDOW_HOURS,
        'quiet_minutes': UIML_EXPORT_QUIET_MINUTES,
        'pending': pending_count(),
        'total_exported': total,
        'running': running is not None,
        'last_batch': last_dict,
        'batches': [row.to_dict() for row in batches],
        'last_parser_activity': (
            _as_local(last_activity).strftime('%d.%m.%Y %H:%M:%S')
            if last_activity else ''
        ),
        'parser_active': parser_active(),
        'schedule_hint': 'Автоматически после цикла парсеров',
    }
