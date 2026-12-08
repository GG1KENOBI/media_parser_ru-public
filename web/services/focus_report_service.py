"""
Фокус-сводки GeNA.

Пользователь выбирает Telegram-каналы и ключевые слова. В сводку попадают
посты, в заголовке или тексте которых встречается хотя бы одно ключевое слово.
Сводки собираются в 09:00, 14:00 и 18:00 и сохраняются в то же SMB-хранилище,
что «Обзор СМИ» и «Происшествия». Почта и внешняя доставка не используются.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections import OrderedDict
from datetime import datetime, time as dt_time, timedelta, timezone
from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from sqlalchemy import func, or_

from ..config import FOCUS_PRESYNC
from ..database import db, FocusReport, FocusRun, ReportArchive, TgChannel, TgPost
from .network_share import save_to_network_share
from .text_normalize import normalize_caption, normalize_news_text
from . import tg_posts_service

log = logging.getLogger(__name__)

_EMOJI_RE = re.compile(
    '[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+'
)
_URL_RE = re.compile(r'https?://\S+|(?:www\.)?t\.me/\S+', re.IGNORECASE)
_PROMO_PREFIX_RE = re.compile(
    r'^(Подписывайтесь|Подпишитесь|Читайте|Источник|Наш сайт|Для связи|'
    r'Telegram|MAX|Forwarded|Переслано|Ваш)\b',
    re.IGNORECASE,
)

FOCUS_SLOTS = ((9, 0), (14, 0), (18, 0))
SCHEDULE_TIMES = ['09:00', '14:00', '18:00']
MAX_FOCUS_REPORTS = 3
MAX_CHANNELS = 200
MAX_KEYWORDS = 50
MAX_KEYWORD_LEN = 80
MAX_FOCUS_POSTS = 500
PREVIEW_LIMIT = 100

ACCENT = RGBColor(0x4F, 0x46, 0xE5)
ACCENT_DARK = RGBColor(0x37, 0x2F, 0x8F)
INK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x6B, 0x72, 0x80)
SOFT_FILL = 'F5F3FF'
HIGHLIGHT_FILL = 'EDE9FE'
LINE_COLOR = 'E5E7EB'
HEAD_FONT = 'Tahoma'
BODY_FONT = 'Calibri'


def now_local():
    return datetime.now()


def _fmt_dt(value, fmt='%d.%m.%Y %H:%M'):
    if value is None:
        return ''
    return value.strftime(fmt)


def _fmt_period(start, end):
    if start.date() == end.date():
        return f'{start:%d.%m.%Y}, {start:%H:%M} — {end:%H:%M}'
    return f'{start:%d.%m.%Y %H:%M} — {end:%d.%m.%Y %H:%M}'


def _display_post_time(value):
    if not value:
        return ''
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime('%d.%m.%Y %H:%M')
    except (ValueError, TypeError):
        return str(value)[:16]


def parse_channels(value):
    if isinstance(value, str):
        raw = re.split(r'[,\n;]+', value)
    else:
        raw = list(value or [])
    result = []
    seen = set()
    for item in raw:
        item = str(item or '').strip()
        item = re.sub(r'^https?://t\.me/', '', item, flags=re.I)
        item = item.strip().lstrip('@').strip('/').lower()
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item)
        if len(result) >= MAX_CHANNELS:
            break
    return result


def parse_keywords(value):
    if isinstance(value, str):
        raw = re.split(r'[,\n;]+', value)
    else:
        raw = list(value or [])
    result = []
    seen = set()
    for item in raw:
        item = re.sub(r'\s+', ' ', str(item or '')).strip()
        if not item:
            continue
        lower = item.lower()
        if lower in seen:
            continue
        seen.add(lower)
        result.append(item[:MAX_KEYWORD_LEN])
        if len(result) >= MAX_KEYWORDS:
            break
    return result


def latest_slot_key(now=None):
    now = now or now_local()
    for hours, minutes in reversed(FOCUS_SLOTS):
        candidate = datetime.combine(now.date(), dt_time(hours, minutes))
        if candidate <= now:
            return candidate.strftime('%Y-%m-%d %H:%M')
    previous = now.date() - timedelta(days=1)
    return datetime.combine(previous, dt_time(18, 0)).strftime('%Y-%m-%d %H:%M')


def due_slot(now=None, grace_hours=2.0):
    """Последний слот 09/14/18, который ещё не просрочен с учётом grace."""
    now = now or now_local()
    for day_offset in (0, -1):
        day = now.date() + timedelta(days=day_offset)
        for hours, minutes in reversed(FOCUS_SLOTS):
            candidate = datetime.combine(day, dt_time(hours, minutes))
            if candidate > now:
                continue
            if (now - candidate).total_seconds() <= grace_hours * 3600:
                return candidate.strftime('%Y-%m-%d %H:%M')
            return None
    return None


def slot_window(slot_key):
    slot = datetime.strptime(slot_key, '%Y-%m-%d %H:%M')
    if slot.hour == 9:
        start = datetime.combine(slot.date() - timedelta(days=1), dt_time(18, 0))
    elif slot.hour == 14:
        start = datetime.combine(slot.date(), dt_time(9, 0))
    elif slot.hour == 18:
        start = datetime.combine(slot.date(), dt_time(14, 0))
    else:
        start = slot - timedelta(hours=8)
    return start, slot


def window_for_report(report, slot_key, now=None):
    now = now or now_local()
    if slot_key.startswith('manual'):
        start = report.last_run_at or (now - timedelta(hours=24))
    else:
        slot_start, _ = slot_window(slot_key)
        start = report.last_run_at or slot_start

    if report.created_at and start < report.created_at:
        start = report.created_at
    if start > now:
        start = now - timedelta(hours=1)
    if now - start > timedelta(hours=48):
        start = now - timedelta(hours=48)
    return start, now


def _utc_query_strings(start, end):
    local_tz = now_local().astimezone().tzinfo
    start_utc = start.replace(tzinfo=local_tz).astimezone(timezone.utc)
    end_utc = end.replace(tzinfo=local_tz).astimezone(timezone.utc)
    return (
        start_utc.strftime('%Y-%m-%d %H:%M:%S+00'),
        end_utc.strftime('%Y-%m-%d %H:%M:%S+00'),
    )


def _keyword_regex(keyword):
    """Собрать regex для ключевого слова.

    По умолчанию слова ищутся по границам. Последнее слово длиной 4+
    символов считается основой (санкц -> санкции). Явный суффикс `*`
    включает префиксный поиск принудительно.
    """
    raw = re.sub(r'\s+', ' ', str(keyword or '')).strip()
    if not raw:
        return None
    explicit_prefix = raw.endswith('*')
    if explicit_prefix:
        raw = raw[:-1].rstrip()
    tokens = [token for token in raw.split(' ') if token]
    if not tokens:
        return None

    parts = []
    for index, token in enumerate(tokens):
        escaped = re.escape(token)
        is_last = index == len(tokens) - 1
        prefix = is_last and (explicit_prefix or len(token) >= 4)
        if prefix:
            parts.append(r'(?<!\w)' + escaped + r'\w*')
        else:
            parts.append(r'(?<!\w)' + escaped + r'(?!\w)')
    return re.compile(r'\s+'.join(parts), re.IGNORECASE)


def match_posts(channels, keywords, start, end):
    channels = parse_channels(channels)
    keywords = parse_keywords(keywords)
    if not channels or not keywords:
        return []

    start_key, end_key = _utc_query_strings(start, end)
    rows = (
        TgPost.query
        .filter(func.lower(TgPost.channel_username).in_(channels))
        .filter(TgPost.posted_at >= start_key, TgPost.posted_at <= end_key)
        .filter(or_(
            TgPost.spam_label.is_(None),
            TgPost.spam_label != 'spam',
        ))
        .order_by(TgPost.posted_at.asc(), TgPost.id.asc())
        .all()
    )
    if not rows:
        return []

    channel_rows = (
        TgChannel.query
        .filter(func.lower(TgChannel.username).in_(channels))
        .all()
    )
    channel_names = {
        (channel.username or '').lower(): channel.name or channel.username
        for channel in channel_rows
    }
    keyword_patterns = [
        (keyword, _keyword_regex(keyword)) for keyword in keywords
    ]
    keyword_patterns = [
        (keyword, pattern) for keyword, pattern in keyword_patterns if pattern
    ]
    seen = set()
    result = []
    for post in rows:
        username = (post.channel_username or '').lower()
        key = (username, post.tg_message_id)
        if key in seen:
            continue
        seen.add(key)
        title = normalize_caption(post.title or '')
        text = normalize_news_text(post.text or '')
        haystack = f'{title}\n{text}'
        matched = [
            keyword for keyword, pattern in keyword_patterns
            if pattern.search(haystack)
        ]
        if not matched:
            continue
        result.append({
            'id': post.id,
            'channel_username': post.channel_username or username,
            'channel_name': channel_names.get(username, post.channel_username or username),
            'title': title,
            'text': text,
            'url': post.url or f'https://t.me/{post.channel_username}/{post.tg_message_id}',
            'posted_at': post.posted_at or '',
            'posted_at_display': _display_post_time(post.posted_at),
            'views': post.views or 0,
            'matched_keywords': matched,
        })
    return result


def _keyword_pattern(keywords):
    ordered = sorted(
        {str(k).rstrip('*').strip() for k in keywords if str(k).strip()},
        key=len,
        reverse=True,
    )
    if not ordered:
        return None
    return re.compile('(' + '|'.join(re.escape(k) for k in ordered) + ')', re.IGNORECASE)


def _keyword_set(keywords):
    return {str(k).rstrip('*').strip().lower() for k in keywords if str(k).strip()}


def _shade_run(run, fill):
    rpr = run._element.get_or_add_rPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill)
    rpr.append(shd)


def _shade_cell(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill)
    tc_pr.append(shd)


def _bottom_border(paragraph, color=LINE_COLOR, size='6'):
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), size)
    bottom.set(qn('w:space'), '1')
    bottom.set(qn('w:color'), color)
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def _run(paragraph, text, size=10.5, bold=False, color=INK, italic=False):
    run = paragraph.add_run(text)
    run.font.name = BODY_FONT
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    return run


def _add_keyword_chip(paragraph, keyword):
    run = paragraph.add_run(f' {keyword} ')
    run.font.name = BODY_FONT
    run.font.size = Pt(8.5)
    run.bold = True
    run.font.color.rgb = ACCENT_DARK
    _shade_run(run, HIGHLIGHT_FILL)
    paragraph.add_run(' ')


def _add_highlighted_text(doc, text, keywords, base_size=10.5):
    pattern = _keyword_pattern(keywords)
    keys = _keyword_set(keywords)
    lines = (text or '').splitlines()
    if not lines:
        lines = ['']
    for line in lines:
        if not line.strip():
            spacer = doc.add_paragraph()
            spacer.paragraph_format.space_after = Pt(0)
            spacer.paragraph_format.space_before = Pt(0)
            continue
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        parts = pattern.split(line) if pattern else [line]
        for part in parts:
            if not part:
                continue
            if part.lower() in keys:
                run = _run(paragraph, part, size=base_size, bold=True, color=ACCENT_DARK)
                _shade_run(run, HIGHLIGHT_FILL)
            else:
                _run(paragraph, part, size=base_size)


def _add_header(doc, report, posts, keywords, start, end, truncated):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    _run(p, 'GeNA', size=9.5, bold=True, color=ACCENT)
    _run(p, '  /  ФОКУС', size=9.5, bold=True, color=MUTED)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    _run(p, report.name, size=22, bold=True, color=INK)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    _run(p, 'Фокус-сводка по ключевым словам', size=10.5, bold=True, color=ACCENT)
    _run(p, f'   {_fmt_period(start, end)}', size=9.5, color=MUTED)

    line = doc.add_paragraph()
    line.paragraph_format.space_after = Pt(9)
    _bottom_border(line, color='C7C1F5', size='12')

    table = doc.add_table(rows=1, cols=3)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    stats = (
        ('ПУБЛИКАЦИЙ', str(len(posts))),
        ('КАНАЛОВ', str(len({post['channel_username'] for post in posts}))),
        ('КЛЮЧЕВЫХ СЛОВ', str(len(keywords))),
    )
    for index, (label, value) in enumerate(stats):
        cell = table.cell(0, index)
        _shade_cell(cell, SOFT_FILL)
        cell.width = Cm(5.2)
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(7)
        paragraph.paragraph_format.space_after = Pt(2)
        _run(paragraph, label, size=7.5, bold=True, color=MUTED)
        value_p = cell.add_paragraph()
        value_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        value_p.paragraph_format.space_after = Pt(7)
        _run(value_p, value, size=18, bold=True, color=ACCENT)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)

    label_p = doc.add_paragraph()
    label_p.paragraph_format.space_after = Pt(2)
    _run(label_p, 'КЛЮЧЕВЫЕ СЛОВА', size=7.5, bold=True, color=MUTED)
    chip_p = doc.add_paragraph()
    chip_p.paragraph_format.space_after = Pt(6)
    for keyword in keywords:
        _add_keyword_chip(chip_p, keyword)

    if truncated:
        note = doc.add_paragraph()
        note.paragraph_format.space_after = Pt(6)
        _run(
            note,
            f'Показаны первые {MAX_FOCUS_POSTS} публикаций. Уточните ключевые слова, '
            'если совпадений слишком много.',
            size=8.5,
            italic=True,
            color=MUTED,
        )


def _toc_summary(post, max_len=120):
    """Короткий заголовок для содержания: title или первое предложение."""
    title = normalize_caption(post.get('title') or '')
    text = normalize_news_text(post.get('text') or '')

    def clean(value):
        value = _URL_RE.sub(' ', value or '')
        value = re.sub(
            r'^(Forwarded From|Forwarded from|Переслано из)\s+',
            ' ', value, flags=re.IGNORECASE,
        )
        value = _EMOJI_RE.sub(' ', value)
        # После удаления URL часто остаются пустые скобки.
        value = value.replace('(', ' ').replace(')', ' ')
        value = value.replace('\u200b', ' ').replace('\xa0', ' ')
        value = re.sub(r'\s+', ' ', value)
        return value.strip(' .,:;—-–')

    def first_sentence(value):
        for sentence in re.split(r'(?<=[.!?…])\s+', value):
            sentence = sentence.strip()
            if len(sentence) >= 30 and not _PROMO_PREFIX_RE.match(sentence):
                return sentence
        return ''

    title = clean(title)
    text = clean(text)
    text_sentence = first_sentence(text)

    # RSSHub/парсеры иногда обрезают title до ~80 символов без многоточия:
    # «...жалобу родителей, чьих сыновей-срочников заст». Такой title
    # в содержание не годится — берём первое полное предложение текста.
    title_truncated = (
        not title
        or title.endswith(('...', '…'))
        or (len(title) >= 60 and not re.search(r'[.!?…]$', title))
    )

    candidate = ''
    if (
        title and len(title) >= 15
        and not _PROMO_PREFIX_RE.match(title)
        and not title_truncated
    ):
        candidate = title
    elif text_sentence:
        candidate = text_sentence
    elif title:
        candidate = title
    else:
        candidate = text

    candidate = clean(candidate)
    candidate = re.sub(r'^\d{2,4}(?=[А-ЯЁ])', '', candidate).strip()
    if len(candidate) >= 80:
        # RSSHub иногда начинает текст с повтора заголовка.
        probe = candidate[:50]
        second = candidate.find(probe, 55)
        if second > 0:
            candidate = candidate[:second].strip(' .,:;—-–')
    if len(candidate) > max_len:
        candidate = candidate[:max_len].rsplit(' ', 1)[0].rstrip(' .,:;—-–') + '…'
    return candidate or 'Публикация'


def _add_toc(doc, posts, start, end):
    heading = doc.add_paragraph()
    heading.paragraph_format.space_before = Pt(8)
    heading.paragraph_format.space_after = Pt(4)
    _run(heading, 'СОДЕРЖАНИЕ', size=14, bold=True, color=INK)
    _run(
        heading,
        f'   {len(posts)} публ. · {_fmt_period(start, end)}',
        size=8.5,
        color=MUTED,
    )
    _bottom_border(heading, color='D8D3F7', size='8')

    for index, post in enumerate(posts, 1):
        channel_name = post.get('channel_name') or post.get('channel_username') or 'Канал'
        username = post.get('channel_username') or ''

        title_p = doc.add_paragraph()
        title_p.paragraph_format.space_before = Pt(5)
        title_p.paragraph_format.space_after = Pt(0)
        _run(title_p, f'{index:02d}. ', size=9, bold=True, color=ACCENT)
        _run(title_p, channel_name, size=9.5, bold=True, color=INK)
        if username:
            _run(title_p, f'   @{username}', size=8, color=MUTED)

        summary_p = doc.add_paragraph()
        summary_p.paragraph_format.left_indent = Cm(0.7)
        summary_p.paragraph_format.space_after = Pt(4)
        _run(summary_p, _toc_summary(post), size=9.2, color=INK)


def _add_post(doc, post, keywords):
    meta = doc.add_paragraph()
    meta.paragraph_format.space_before = Pt(2)
    meta.paragraph_format.space_after = Pt(2)
    _run(meta, post.get('posted_at_display') or '', size=8.5, color=MUTED)
    _run(meta, '   ·   ', size=8.5, color=MUTED)
    _run(meta, post.get('url') or '', size=8.5, color=ACCENT)

    title = (post.get('title') or '').strip()
    text = (post.get('text') or '').strip()
    if title and not text.startswith(title[:80]):
        title_p = doc.add_paragraph()
        title_p.paragraph_format.space_after = Pt(2)
        pattern = _keyword_pattern(keywords)
        keys = _keyword_set(keywords)
        parts = pattern.split(title) if pattern else [title]
        for part in parts:
            if not part:
                continue
            if part.lower() in keys:
                run = _run(title_p, part, size=11.5, bold=True, color=ACCENT_DARK)
                _shade_run(run, HIGHLIGHT_FILL)
            else:
                _run(title_p, part, size=11.5, bold=True, color=INK)

    _add_highlighted_text(doc, text, keywords, base_size=10.5)

    separator = doc.add_paragraph()
    separator.paragraph_format.space_before = Pt(2)
    separator.paragraph_format.space_after = Pt(4)
    _bottom_border(separator, color=LINE_COLOR, size='4')


def _add_empty_state(doc, start, end, keywords):
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    _shade_cell(cell, SOFT_FILL)
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(18)
    paragraph.paragraph_format.space_after = Pt(6)
    _run(paragraph, 'Совпадений не найдено', size=14, bold=True, color=INK)
    hint = cell.add_paragraph()
    hint.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hint.paragraph_format.space_after = Pt(18)
    _run(
        hint,
        f'За период {_fmt_period(start, end)} ни в одном посте не встретились '
        'выбранные ключевые слова.',
        size=9.5,
        color=MUTED,
    )
    if keywords:
        chip_p = cell.add_paragraph()
        chip_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        chip_p.paragraph_format.space_after = Pt(18)
        for keyword in keywords:
            _add_keyword_chip(chip_p, keyword)


def _add_footer(doc):
    section = doc.sections[0]
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(
        footer,
        f'Сформировано GeNA · {now_local():%d.%m.%Y %H:%M} · внутренний документ',
        size=8,
        color=MUTED,
    )


def build_focus_docx(report, posts, keywords, start, end, truncated=False):
    doc = Document()
    doc.core_properties.title = report.name
    doc.core_properties.author = 'GeNA'
    doc.core_properties.comments = 'Фокус-сводка по ключевым словам'

    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(1.7)
    section.right_margin = Cm(1.7)

    normal = doc.styles['Normal']
    normal.font.name = BODY_FONT
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(3)
    normal.element.rPr.rFonts.set(qn('w:eastAsia'), BODY_FONT)

    _add_header(doc, report, posts, keywords, start, end, truncated)

    if not posts:
        _add_empty_state(doc, start, end, keywords)
    else:
        doc.add_page_break()
        _add_toc(doc, posts, start, end)
        doc.add_page_break()

        grouped = OrderedDict()
        for post in posts:
            grouped.setdefault(post['channel_username'], []).append(post)

        for username, items in grouped.items():
            heading = doc.add_paragraph()
            heading.paragraph_format.space_before = Pt(10)
            heading.paragraph_format.space_after = Pt(3)
            _run(heading, items[0].get('channel_name') or username, size=13, bold=True, color=INK)
            _run(heading, f'   @{username}', size=9, color=MUTED)
            _run(heading, f'   ·   {len(items)} публ.', size=9, color=MUTED)
            _bottom_border(heading, color='D8D3F7', size='8')
            for post in items:
                _add_post(doc, post, post.get('matched_keywords') or keywords)

    _add_footer(doc)
    return doc


def _safe_filename(value):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', str(value or ''))
    text = re.sub(r'\s+', ' ', text).strip(' .')
    return (text or 'Фокус-сводка')[:120]


def _write_archive_and_run(report, slot_key, posts, save_path, file_name, status, error):
    archive_status = 'success' if save_path else 'error'
    archive = ReportArchive(
        user_id=report.user_id,
        report_type=f'Фокус · {report.name}',
        file_name=file_name,
        save_path=save_path,
        news_count=len(posts),
        status=archive_status,
        error_message=error,
    )
    run = FocusRun(
        focus_report_id=report.id,
        slot=slot_key,
        status=status,
        file_name=file_name,
        save_path=save_path,
        post_count=len(posts),
        post_ids=json.dumps([post['id'] for post in posts], ensure_ascii=False),
        error=error,
    )
    db.session.add(archive)
    db.session.add(run)
    db.session.commit()


def refresh_focus_channels(channels, progress_callback=None):
    """Подтянуть свежие посты выбранных каналов перед сборкой сводки.

    Глобальный sync идёт партиями по 25 каналов и при 779 каналах может
    проходить по кругу больше 12 часов. Для фокус-сводки это неприемлемо:
    перед сборкой обновляем именно её каналы.
    """
    if not FOCUS_PRESYNC:
        return []
    usernames = parse_channels(channels)
    if not usernames:
        return []

    rows = (
        TgChannel.query
        .filter(func.lower(TgChannel.username).in_(usernames))
        .all()
    )
    rows.sort(key=lambda ch: ch.tg_last_sync_at or datetime.min)
    errors = []
    now = datetime.utcnow()
    for index, channel in enumerate(rows):
        if progress_callback:
            progress_callback(
                1 + int(index / max(len(rows), 1) * 8),
                f'Фокус: обновление @{channel.username}',
            )
        # Если канал только что синхронизировали — не дёргаем повторно.
        if (
            channel.tg_last_sync_at
            and (now - channel.tg_last_sync_at) < timedelta(minutes=10)
            and not channel.tg_last_error
        ):
            continue
        try:
            tg_posts_service.sync_channel(channel)
        except Exception as exc:
            db.session.rollback()
            errors.append(f'@{channel.username}: {str(exc)[:250]}')
            channel = db.session.get(TgChannel, channel.id)
            if channel is not None:
                channel.tg_last_error = str(exc)[:500]
                channel.tg_last_sync_at = datetime.utcnow()
                db.session.commit()
            log.warning('Фокус: не удалось обновить @%s: %s', channel.username if channel else '?', exc)

    found = {(ch.username or '').lower() for ch in rows}
    for username in usernames:
        if username not in found:
            errors.append(f'@{username}: канал не найден в справочнике')
    return errors


def run_focus_report(report, slot_key, progress_callback=None):
    start, end = window_for_report(report, slot_key)
    keywords = report.keywords_list()
    channels = report.channels_list()
    sync_errors = refresh_focus_channels(channels, progress_callback)
    posts = match_posts(channels, keywords, start, end)
    total = len(posts)
    truncated = total > MAX_FOCUS_POSTS
    shown = posts[:MAX_FOCUS_POSTS]

    doc = build_focus_docx(report, shown, keywords, start, end, truncated=truncated)
    file_stem = f'Фокус — {_safe_filename(report.name)}'
    save_path = save_to_network_share(doc, file_stem, file_stem=file_stem)
    file_name = os.path.basename(save_path) if save_path else f'{file_stem}.docx'
    error = None if save_path else 'Не удалось сохранить файл на сетевое хранилище'
    if sync_errors:
        warning = 'Не удалось обновить каналы: ' + '; '.join(sync_errors[:5])
        error = f'{error}; {warning}' if error else warning

    if save_path:
        status = 'empty' if not shown else 'success'
        report.last_run_at = end
        report.last_status = status
        report.last_error = None
    else:
        status = 'error'
        report.last_status = 'error'
        report.last_error = error

    _write_archive_and_run(
        report, slot_key, shown, save_path, file_name, status, error,
    )
    return {
        'id': report.id,
        'name': report.name,
        'status': status,
        'post_count': len(shown),
        'total_matches': total,
        'truncated': truncated,
        'file_name': file_name,
        'save_path': save_path,
        'error': error,
        'sync_errors': sync_errors,
    }


def run_focus_reports(report_ids, slot_key, progress_callback=None):
    reports = []
    for report_id in report_ids or []:
        report = db.session.get(FocusReport, int(report_id))
        if report is not None and report.is_active:
            reports.append(report)

    results = []
    total_posts = 0
    for index, report in enumerate(reports):
        if progress_callback:
            progress_callback(
                int(index / max(len(reports), 1) * 100),
                f'Фокус: {report.name} ({index + 1}/{len(reports)})',
            )
        try:
            result = run_focus_report(report, slot_key, progress_callback)
        except Exception as exc:
            db.session.rollback()
            report.last_status = 'error'
            report.last_error = str(exc)[:2000]
            db.session.commit()
            result = {
                'id': report.id,
                'name': report.name,
                'status': 'error',
                'post_count': 0,
                'error': str(exc),
            }
        results.append(result)
        total_posts += int(result.get('post_count') or 0)

    if progress_callback:
        progress_callback(100, f'Фокус: готово, публикаций {total_posts}')
    return {
        'reports': results,
        'total_posts': total_posts,
        'slot': slot_key,
    }


def claim_due(slot_key):
    """Атомарно забирает активные сводки для слота. Возвращает список id."""
    due = (
        FocusReport.query
        .filter_by(is_active=True)
        .filter(or_(FocusReport.last_slot.is_(None), FocusReport.last_slot != slot_key))
        .all()
    )
    claimed = []
    for report in due:
        if not report.channels_list() or not report.keywords_list():
            continue
        updated = (
            FocusReport.query
            .filter(
                FocusReport.id == report.id,
                or_(FocusReport.last_slot.is_(None), FocusReport.last_slot != slot_key),
            )
            .update(
                {
                    FocusReport.last_slot: slot_key,
                    FocusReport.last_status: 'running',
                    FocusReport.last_error: None,
                },
                synchronize_session=False,
            )
        )
        if updated:
            claimed.append(report.id)
    db.session.commit()
    return claimed


def reset_claim(report_ids, error):
    if not report_ids:
        return
    FocusReport.query.filter(FocusReport.id.in_(report_ids)).update(
        {
            FocusReport.last_slot: None,
            FocusReport.last_status: 'error',
            FocusReport.last_error: str(error)[:2000],
        },
        synchronize_session=False,
    )
    db.session.commit()


def preview_report(report, hours=24, limit=PREVIEW_LIMIT):
    end = now_local()
    start = end - timedelta(hours=max(1, min(168, int(hours or 24))))
    posts = match_posts(report.channels_list(), report.keywords_list(), start, end)
    return {
        'posts': posts[:limit],
        'total': len(posts),
        'truncated': len(posts) > limit,
        'start': start.isoformat(),
        'end': end.isoformat(),
        'start_display': _fmt_period(start, end),
        'keywords': report.keywords_list(),
        'channels': report.channels_list(),
    }


def preview_draft(channels, keywords, hours=24, limit=PREVIEW_LIMIT):
    end = now_local()
    start = end - timedelta(hours=max(1, min(168, int(hours or 24))))
    normalized_channels = parse_channels(channels)
    normalized_keywords = parse_keywords(keywords)
    posts = match_posts(normalized_channels, normalized_keywords, start, end)
    return {
        'posts': posts[:limit],
        'total': len(posts),
        'truncated': len(posts) > limit,
        'start': start.isoformat(),
        'end': end.isoformat(),
        'start_display': _fmt_period(start, end),
        'keywords': normalized_keywords,
        'channels': normalized_channels,
    }
