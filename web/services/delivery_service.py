"""Доставка готовых сводок: почта и синхронизация DOCX на другой сервер.

Логика перенесена из двух старых программ:
  * structured_project/src/send_news.py — письмо «Обзор СМИ» по SMTP;
  * Служебная/sync_gui.py — обновление полей Word и копирование на
    \\\\192.168.11.250\\Svodka_3A по ключевому слову.

Все действия логируются в delivery_logs и видны в разделе «Доставка».
"""

import json
import logging
import os
import shutil
import smtplib
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import docx

from ..config import (
    BASE_DIR,
    DELIVERY_LEGACY_STATE,
    DELIVERY_SOURCE,
    DELIVERY_SYNC_DEST,
    DELIVERY_SYNC_USER,
    DELIVERY_SYNC_PASS,
    EMAIL_BODY,
    EMAIL_CHECK_INTERVAL_MIN,
    EMAIL_CROP_PARAGRAPHS,
    EMAIL_MIN_FILE_AGE_SEC,
    EMAIL_REPORT_KEYWORD,
    EMAIL_SUBJECT,
    EMAIL_WINDOW_END,
    EMAIL_WINDOW_START,
    MAIL_TO,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
    SYNC_GRACE_MINUTES,
    SYNC_UPDATE_WORD,
)
from ..database import (
    DeliveryLog,
    EmailDelivery,
    SyncTask,
    db,
)

log = logging.getLogger('delivery')

_EMAIL_LOCK = threading.Lock()
_SYNC_LOCK = threading.Lock()


# ─── Даты, файлы, готовность ────────────────────────────────────

def parse_date(value):
    """Принимает ДД.ММ.ГГГГ или YYYY-MM-DD."""
    value = (value or '').strip()
    for fmt in ('%d.%m.%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _source_day(target_date):
    r"""Папка ...\<год>\<ММ - Месяц>\ДД.ММ.ГГГГ или None."""
    year_dir = Path(DELIVERY_SOURCE) / str(target_date.year)
    if not year_dir.is_dir():
        return None
    month_token = f'{target_date.month:02d}'
    try:
        month_dirs = sorted(p for p in year_dir.iterdir() if p.is_dir())
    except OSError:
        return None
    for month_dir in month_dirs:
        if month_token not in month_dir.name:
            continue
        day_dir = month_dir / target_date.strftime('%d.%m.%Y')
        if day_dir.is_dir():
            return day_dir
    return None


def find_report(target_date, keyword=EMAIL_REPORT_KEYWORD):
    """Самый свежий DOCX с ключевым словом за дату."""
    day_dir = _source_day(target_date)
    if day_dir is None:
        return None
    try:
        candidates = [
            p for p in day_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() == '.docx'
            and not p.name.startswith('~$')
            and keyword.lower() in p.name.lower()
        ]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def report_ready(path):
    """(готово, причина). Проверяет размер, возраст и читаемость DOCX."""
    if not path:
        return False, 'файл сводки не найден'
    p = Path(path)
    try:
        stat = p.stat()
    except OSError as exc:
        return False, f'файл недоступен: {exc}'
    if stat.st_size <= 0:
        return False, 'файл пустой'
    age = time.time() - stat.st_mtime
    if age < EMAIL_MIN_FILE_AGE_SEC:
        return False, f'файл ещё слишком свежий ({int(age)} сек.)'
    try:
        docx.Document(str(p))
    except Exception as exc:
        return False, f'файл не читается как DOCX: {exc}'
    return True, 'файл готов'


def _temp_path(target_date):
    directory = Path(BASE_DIR) / 'runtime' / 'delivery'
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f'temp_{target_date:%Y%m%d}.docx'


def _crop_report(source, target):
    document = docx.Document(str(source))
    count = max(0, min(EMAIL_CROP_PARAGRAPHS, len(document.paragraphs)))
    for paragraph in reversed(document.paragraphs[:count]):
        element = paragraph._element
        element.getparent().remove(element)
    document.save(str(target))


# ─── Журнал и состояние почты ───────────────────────────────────

def _new_log(kind, target_date=None, recipient=None, message=''):
    row = DeliveryLog(
        kind=kind,
        target_date=target_date,
        recipient=recipient,
        status='running',
        message=message,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _finish_log(row, status, message=None, detail=''):
    row.status = status
    if message:
        row.message = message
    row.detail = detail or ''
    row.finished_at = datetime.utcnow()
    db.session.commit()


def _smtp_ready():
    return bool(SMTP_HOST and SMTP_PORT and SMTP_USER and SMTP_PASSWORD and MAIL_TO)


def _sent_recipients(iso_date):
    rows = EmailDelivery.query.filter_by(
        report_date=iso_date, status='sent'
    ).all()
    return {row.recipient for row in rows}


def _record_recipient(iso_date, recipient, status, error=None):
    row = EmailDelivery.query.filter_by(
        report_date=iso_date, recipient=recipient
    ).first()
    if row is None:
        row = EmailDelivery(report_date=iso_date, recipient=recipient)
    row.status = status
    row.error = error
    row.sent_at = datetime.utcnow()
    db.session.add(row)
    db.session.commit()


def test_smtp():
    if not _smtp_ready():
        return {'ok': False, 'error': 'SMTP не настроен (SMTP_USER/PASSWORD/MAIL_TO)'}
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
            smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.noop()
        row = _new_log('email', message='Проверка SMTP')
        _finish_log(row, 'success', 'SMTP: подключение и авторизация успешны')
        return {'ok': True, 'host': SMTP_HOST, 'port': SMTP_PORT, 'user': SMTP_USER}
    except Exception as exc:
        row = _new_log('email', message='Проверка SMTP')
        _finish_log(row, 'error', f'SMTP: {exc}')
        return {'ok': False, 'error': str(exc)}


# ─── Почта ──────────────────────────────────────────────────────

def email_target_date(now=None):
    """19:00–00:30: после полуночи ещё вчерашняя сводка."""
    now = now or datetime.now()
    try:
        start_h, start_m = map(int, EMAIL_WINDOW_START.split(':'))
        end_h, end_m = map(int, EMAIL_WINDOW_END.split(':'))
    except (TypeError, ValueError):
        return None
    minutes = now.hour * 60 + now.minute
    start = start_h * 60 + start_m
    end = end_h * 60 + end_m
    if end <= start:
        if minutes >= start:
            return now.date()
        if minutes <= end:
            return now.date() - timedelta(days=1)
        return None
    if start <= minutes <= end:
        return now.date()
    return None


def email_check_due(now=None):
    """Возвращает дату, если есть готовая сводка и есть кому отправить."""
    if not _smtp_ready():
        return None
    target = email_target_date(now)
    if target is None:
        return None
    iso = target.isoformat()
    if set(MAIL_TO).issubset(_sent_recipients(iso)):
        return None
    path = find_report(target)
    ready, _ = report_ready(path)
    return target if ready else None


def send_email_for_date(target_date, force=False, manual=False,
                        user_id=None, dry_run=False):
    """Отправляет сводку за дату. Возвращает словарь результата."""
    if not _smtp_ready():
        return {'status': 'error', 'error': 'SMTP не настроен'}

    iso = target_date.isoformat()
    with _EMAIL_LOCK:
        if force and not dry_run:
            EmailDelivery.query.filter_by(report_date=iso).delete()
            db.session.commit()

        sent = _sent_recipients(iso)
        pending = [recipient for recipient in MAIL_TO if recipient not in sent]

        if not dry_run and not pending:
            return {
                'status': 'skipped',
                'message': f'Все адресаты уже получили сводку за {target_date:%d.%m.%Y}',
            }

        report = find_report(target_date)
        ready, reason = report_ready(report)
        if not ready:
            if manual or dry_run:
                row = _new_log(
                    'email', iso,
                    message=f'Проверка сводки за {target_date:%d.%m.%Y}',
                )
                _finish_log(row, 'error', reason)
            return {
                'status': 'not_ready',
                'error': reason,
                'file': str(report) if report else '',
            }

        try:
            attachment = _temp_path(target_date)
            _crop_report(report, attachment)
        except Exception as exc:
            row = _new_log('email', iso, message='Подготовка вложения')
            _finish_log(row, 'error', f'Не удалось обрезать DOCX: {exc}')
            return {'status': 'error', 'error': str(exc)}

        log_row = _new_log(
            'email', iso,
            message=f'Отправка {Path(report).name}',
        )

        if dry_run:
            try:
                with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
                    smtp.login(SMTP_USER, SMTP_PASSWORD)
                    smtp.noop()
                _finish_log(
                    log_row, 'success',
                    f'dry-run: SMTP OK, файл {Path(report).name}, '
                    f'получателей {len(pending)}',
                )
                return {
                    'status': 'dry_run',
                    'file': str(report),
                    'attachment': str(attachment),
                    'recipients': pending,
                }
            except Exception as exc:
                _finish_log(log_row, 'error', f'dry-run SMTP: {exc}')
                return {'status': 'error', 'error': str(exc)}

        sent_ok = []
        errors = []
        try:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=60) as smtp:
                smtp.login(SMTP_USER, SMTP_PASSWORD)
                for recipient in pending:
                    msg = MIMEMultipart()
                    msg['From'] = SMTP_FROM
                    msg['To'] = recipient
                    msg['Subject'] = EMAIL_SUBJECT
                    msg.attach(MIMEText(EMAIL_BODY, 'plain', 'utf-8'))
                    with open(attachment, 'rb') as fh:
                        part = MIMEApplication(fh.read(), Name='news.docx')
                    part['Content-Disposition'] = 'attachment; filename=news.docx'
                    msg.attach(part)
                    try:
                        refused = smtp.sendmail(
                            SMTP_USER, [recipient], msg.as_string()
                        )
                        if refused:
                            raise RuntimeError(f'SMTP отказал: {refused}')
                        _record_recipient(iso, recipient, 'sent')
                        sent_ok.append(recipient)
                    except Exception as exc:
                        errors.append(recipient)
                        _record_recipient(iso, recipient, 'error', str(exc))
        except Exception as exc:
            _finish_log(log_row, 'error', f'SMTP: {exc}')
            return {
                'status': 'error',
                'error': str(exc),
                'sent': sent_ok,
                'failed': errors,
            }

        all_sent = set(MAIL_TO).issubset(_sent_recipients(iso))
        if all_sent:
            status = 'success'
        elif sent_ok:
            status = 'partial'
        else:
            status = 'error'
        detail = '\n'.join(
            [f'ok: {r}' for r in sent_ok] + [f'error: {r}' for r in errors]
        )
        _finish_log(
            log_row, status,
            f'Отправлено {len(sent_ok)}, ошибок {len(errors)}',
            detail,
        )
        return {
            'status': status,
            'sent': sent_ok,
            'failed': errors,
            'file': str(report),
        }


# ─── Синхронизация DOCX на другой сервер ────────────────────────

def _is_dir_safe(path):
    try:
        return Path(path).is_dir()
    except OSError:
        return False


def _ensure_sync_dest():
    """Проверяет приёмник и при необходимости монтирует UNC с явной учёткой."""
    dest = Path(DELIVERY_SYNC_DEST)
    if _is_dir_safe(dest):
        return True
    print(f'[Sync] dest={DELIVERY_SYNC_DEST!r} user={DELIVERY_SYNC_USER!r} '
          f'pass_set={bool(DELIVERY_SYNC_PASS)}', flush=True)
    if (os.name == 'nt'
            and str(DELIVERY_SYNC_DEST).startswith('\\\\')
            and DELIVERY_SYNC_USER
            and DELIVERY_SYNC_PASS):
        try:
            subprocess.run(
                ['net', 'use', str(DELIVERY_SYNC_DEST), '/delete', '/y'],
                capture_output=True, text=True, timeout=15,
                stdin=subprocess.DEVNULL,
            )
            result = subprocess.run(
                ['net', 'use', str(DELIVERY_SYNC_DEST), DELIVERY_SYNC_PASS,
                 f'/USER:{DELIVERY_SYNC_USER}', '/persistent:no'],
                capture_output=True, text=True, timeout=15,
                stdin=subprocess.DEVNULL,
            )
            print(f'[Sync] net use rc={result.returncode} '
                  f'out={result.stdout.strip()[:300]!r} '
                  f'err={result.stderr.strip()[:300]!r}', flush=True)
        except subprocess.TimeoutExpired:
            print('[Sync] net use timeout', flush=True)
            log.warning('Таймаут подключения каталога синхронизации')
        except Exception as exc:
            print(f'[Sync] mount error: {type(exc).__name__}', flush=True)
            log.warning('Не удалось подключить каталог синхронизации: %s',
                        type(exc).__name__)
    return _is_dir_safe(dest)


def _sync_files(files, target_date):
    dest_dir = Path(DELIVERY_SYNC_DEST)
    results = {'copied': 0, 'skipped': 0, 'errors': 0}
    if not _ensure_sync_dest():
        row = _new_log('sync', target_date.isoformat(),
                       message='Проверка каталога назначения')
        _finish_log(row, 'error', f'Каталог недоступен: {DELIVERY_SYNC_DEST}')
        results['errors'] += 1
        return results

    with _SYNC_LOCK:
        word = None
        pythoncom = None
        word_error = None
        if SYNC_UPDATE_WORD:
            try:
                import pythoncom as pythoncom_module
                import win32com.client
                pythoncom = pythoncom_module
                pythoncom.CoInitialize()
                word = win32com.client.DispatchEx('Word.Application')
                word.Visible = False
                word.DisplayAlerts = 0
            except Exception as exc:
                word_error = str(exc)
                if word is not None:
                    try:
                        word.Quit()
                    except Exception:
                        pass
                    word = None

        if word_error:
            log.warning('Word COM недоступен, копирую без обновления полей: %s',
                        word_error)
        try:
            for source in files:
                row = _new_log(
                    'sync', target_date.isoformat(),
                    message=f'Синхронизация {source.name}',
                )
                try:
                    if word is not None:
                        document = word.Documents.Open(str(source))
                        try:
                            document.Fields.Update()
                            document.Save()
                        finally:
                            document.Close(SaveChanges=0)
                    dest = dest_dir / source.name
                    if not dest.exists() or source.stat().st_mtime > dest.stat().st_mtime:
                        shutil.copy2(source, dest)
                        action = 'скопировано'
                        results['copied'] += 1
                    else:
                        action = 'актуально, пропущено'
                        results['skipped'] += 1
                    _finish_log(row, 'success', f'{source.name}: {action}')
                except Exception as exc:
                    results['errors'] += 1
                    _finish_log(row, 'error', f'{source.name}: {exc}')
        finally:
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
    return results


def sync_for_keyword(keyword, target_date=None, user_id=None, manual=False):
    """Обновляет поля Word и копирует подходящие DOCX за дату."""
    target_date = target_date or date.today()
    day_dir = _source_day(target_date)
    if day_dir is None:
        row = _new_log('sync', target_date.isoformat(),
                       message=f'Поиск «{keyword}»')
        _finish_log(row, 'skipped', f'«{keyword}»: папка за дату не найдена')
        return {'status': 'skipped', 'message': 'Папка за дату не найдена'}

    try:
        files = sorted(
            p for p in day_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() == '.docx'
            and not p.name.startswith('~$')
            and keyword.lower() in p.name.lower()
        )
    except OSError as exc:
        row = _new_log('sync', target_date.isoformat(),
                       message=f'Поиск «{keyword}»')
        _finish_log(row, 'error', f'Ошибка чтения папки: {exc}')
        return {'status': 'error', 'error': str(exc)}

    if not files:
        row = _new_log('sync', target_date.isoformat(),
                       message=f'Поиск «{keyword}»')
        _finish_log(row, 'skipped', f'«{keyword}»: файлы не найдены')
        return {'status': 'skipped', 'message': 'Файлы не найдены'}

    result = _sync_files(files, target_date)
    result['status'] = 'success' if not result['errors'] else 'partial'
    result['files'] = [p.name for p in files]
    return result


def due_sync_tasks(now=None):
    """Задачи, время которых наступило (с grace-окном), без повторов за день."""
    now = now or datetime.now()
    today = now.date().isoformat()
    due = []
    for task in SyncTask.query.filter_by(active=True).all():
        try:
            hh, mm = map(int, (task.time or '').split(':'))
        except (TypeError, ValueError):
            continue
        scheduled = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if scheduled > now:
            continue
        if (now - scheduled).total_seconds() > SYNC_GRACE_MINUTES * 60:
            continue
        if task.last_run_date == today:
            continue
        due.append(task)
    if due:
        for task in due:
            task.last_run_date = today
        db.session.commit()
    return due


def seed_sync_tasks():
    """Первичное расписание из старой программы «Служебная»."""
    if SyncTask.query.count() > 0:
        return 0
    defaults = [
        ('обзор', '23:45'),
        ('суточные', '10:00'),
        ('обзор', '10:00'),
    ]
    for keyword, run_time in defaults:
        db.session.add(SyncTask(keyword=keyword, time=run_time, active=True))
    db.session.commit()
    return len(defaults)


def import_legacy_email_state():
    """Один раз импортирует send_state.json старой рассылки."""
    if EmailDelivery.query.count() > 0:
        return 0
    path = Path(DELIVERY_LEGACY_STATE)
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    added = 0
    for report_date, day in data.items():
        if not isinstance(day, dict):
            continue
        recipients = day.get('sent_recipients') or []
        if not recipients and day.get('completed'):
            recipients = MAIL_TO
        for recipient in recipients:
            if EmailDelivery.query.filter_by(
                report_date=report_date, recipient=recipient
            ).first():
                continue
            db.session.add(EmailDelivery(
                report_date=report_date,
                recipient=recipient,
                status='sent',
                sent_at=datetime.utcnow(),
            ))
            added += 1
    if added:
        db.session.commit()
    return added


# ─── Для API ────────────────────────────────────────────────────

def overview():
    tasks = [t.to_dict() for t in SyncTask.query.order_by(SyncTask.time).all()]
    logs = [row.to_dict() for row in DeliveryLog.query.order_by(
        DeliveryLog.created_at.desc()
    ).limit(50).all()]
    try:
        source_ok = Path(DELIVERY_SOURCE).is_dir()
    except OSError:
        source_ok = False
    try:
        dest_ok = _ensure_sync_dest()
    except OSError:
        dest_ok = False
    return {
        'smtp_configured': _smtp_ready(),
        'smtp_host': SMTP_HOST,
        'smtp_port': SMTP_PORT,
        'smtp_user': SMTP_USER,
        'smtp_from': SMTP_FROM,
        'mail_to': MAIL_TO,
        'source': DELIVERY_SOURCE,
        'source_available': source_ok,
        'sync_dest': DELIVERY_SYNC_DEST,
        'sync_dest_available': dest_ok,
        'sync_update_word': SYNC_UPDATE_WORD,
        'email_keyword': EMAIL_REPORT_KEYWORD,
        'email_window': f'{EMAIL_WINDOW_START}–{EMAIL_WINDOW_END}',
        'tasks': tasks,
        'logs': logs,
    }


def list_logs(kind=None, limit=100):
    query = DeliveryLog.query
    if kind in ('email', 'sync'):
        query = query.filter_by(kind=kind)
    return [row.to_dict() for row in query.order_by(
        DeliveryLog.created_at.desc()
    ).limit(max(1, min(limit, 500))).all()]
