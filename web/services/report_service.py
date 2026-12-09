"""
Сборка и публикация отчётов.

Одно место, где DOCX-буфер превращается в файл на SMB и запись в архиве.
Используется и синхронным экспортом, и фоновыми задачами, и авто-сводками.
"""

import traceback
from io import BytesIO

from docx import Document as DocxDocument

from ..database import db, ReportArchive
from .network_share import save_to_network_share, get_file_name
from .report_builder import generate_report_docx, generate_simple_docx


def classified_to_tuples(classified):
    """Приводит рубрики к формату report_builder: [(title, text, source, pdate)]."""
    result = {}
    for rubric, items in (classified or {}).items():
        rows = []
        for item in items or []:
            if isinstance(item, dict):
                rows.append((
                    item.get('title', '') or '',
                    item.get('text', '') or '',
                    item.get('source', '') or '',
                    item.get('pdate', '') or '',
                ))
            else:
                rows.append(tuple(item)[:4])
        result[rubric] = rows
    return result


def count_news(classified):
    return sum(len(items or []) for items in (classified or {}).values())


def resolve_user_id(value, default=1):
    """Id пользователя по логину или числовому id (для авто-сводок)."""
    if not value:
        return default
    try:
        from ..database import User
        text_value = str(value).strip()
        if text_value.isdigit():
            user = db.session.get(User, int(text_value))
        else:
            user = User.query.filter_by(username=text_value).first()
        return user.id if user else default
    except Exception:
        traceback.print_exc()
        return default


def save_buffer(buf, report_type):
    """Сохраняет DOCX-буфер на сетевой диск. Возвращает путь или None."""
    try:
        doc = DocxDocument(BytesIO(buf.getvalue()))
        return save_to_network_share(doc, report_type)
    except Exception as e:
        print(f"[Report] Не удалось сохранить на сетевой диск: {e}")
        traceback.print_exc()
        return None


def write_archive(user_id, report_type, save_path, news_count):
    """Пишет запись в архив. Ошибки архива не должны рушить отчёт."""
    try:
        entry = ReportArchive(
            user_id=user_id,
            report_type=report_type,
            file_name=get_file_name(report_type),
            save_path=save_path,
            news_count=news_count,
            status='success' if save_path else 'error',
            error_message=None if save_path else 'Не удалось сохранить на сетевой диск',
        )
        db.session.add(entry)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"[Report] Ошибка записи в архив: {e}")
        traceback.print_exc()


def _publish(buf, report_type, user_id, news_count):
    save_path = save_buffer(buf, report_type)
    write_archive(user_id, report_type, save_path, news_count)
    return {
        'save_path': save_path,
        'file_name': get_file_name(report_type),
        'news_count': news_count,
    }


def publish_classified(classified, report_type, user_id, executive_summary=None):
    """Собирает рубрицированный отчёт, сохраняет и архивирует."""
    tuples = classified_to_tuples(classified)
    news_count = count_news(classified)
    buf = generate_report_docx(tuples, report_type, executive_summary=executive_summary)
    return _publish(buf, report_type, user_id, news_count)


def publish_simple(news_items, report_type, user_id):
    """Резервный простой отчёт без рубрикации."""
    buf = generate_simple_docx(news_items, report_type)
    return _publish(buf, report_type, user_id, len(news_items or []))
