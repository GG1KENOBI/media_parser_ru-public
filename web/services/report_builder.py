"""
Сервис генерации DOCX-отчётов (точь-в-точь как create_report в uishka.py).
"""

import os
import re
from io import BytesIO
from datetime import datetime

from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

from ..config import (
    BASE_DIR,
    RUBRIC_TRANSLATIONS_ECONOMY, RUBRIC_TRANSLATIONS_CHP,
    SMI_GROUPS, SMI_SEPARATE_CATEGORIES,
    MONTH_TRANSLATIONS_GENITIVE,
)
from .text_normalize import normalize_caption, normalize_news_text


def _clean_news_text(text):
    """Очистка текста новости от мусора."""
    text = normalize_news_text(text)
    text = re.sub(r'\[.{0,10}\]', '', text)
    text = re.sub(r'Ссылки:.*$', '', text, flags=re.DOTALL)
    text = re.sub(r'Изображения:.*$', '', text, flags=re.DOTALL)
    return text.strip()


def _split_to_paragraphs(text):
    """Разбивает текст на параграфы."""
    paragraphs = re.split(r'\r|\n|\\\\', text)
    if len(paragraphs) == 1:
        sentences = re.split(r'(?<=[.!?])\s+', text)
        paragraphs = [' '.join(sentences[i:i + 3]) for i in range(0, len(sentences), 3)]
    return [p.strip() for p in paragraphs if p.strip()]


def _format_date(pdate_str):
    """Парсит дату и приводит к формату ДД-ММ-ГГГГ ЧЧ:ММ:СС."""
    for fmt in ('%Y-%d-%m %H:%M:%S', '%d.%m.%Y %H:%M', '%Y-%m-%d %H:%M:%S', '%d.%m.%Y %H:%M:%S'):
        try:
            date_object = datetime.strptime(pdate_str, fmt)
            return date_object.strftime('%d-%m-%Y %H:%M:%S')
        except (ValueError, TypeError):
            continue
    return pdate_str


def _add_header_runs(paragraph, items):
    """Добавляет серию жирных run с шрифтом Tahoma."""
    for text, size in items:
        run = paragraph.add_run(text)
        run.bold = True
        run.font.name = 'Tahoma'
        run.font.size = Pt(size)


def _add_doc_header(doc, report_type, report_time=None):
    """Добавляет шапку документа (таблица с логотипом и заголовком)."""
    table = doc.add_table(rows=1, cols=2)
    table.style = 'Table Grid'

    # Фон и границы ячеек
    for row in table.rows:
        row.height = Cm(3.5)
        for cell in row.cells:
            cell._element.get_or_add_tcPr().append(
                parse_xml(
                    r'<w:tcBorders %s><w:top w:val="nil"/><w:left w:val="nil"/>'
                    r'<w:bottom w:val="single" w:sz="12" w:color="943436" w:space="0"/>'
                    r'<w:right w:val="nil"/></w:tcBorders>' % nsdecls('w'))
            )
            cell._element.get_or_add_tcPr().append(
                parse_xml(r'<w:shd %s w:fill="F2F2F2"/>' % nsdecls('w'))
            )
            # Вертикальное выравнивание по центру
            cell._element.get_or_add_tcPr().append(
                parse_xml(r'<w:vAlign %s w:val="center"/>' % nsdecls('w'))
            )

    cell_with_image = table.cell(0, 0)
    cell_with_text = table.cell(0, 1)
    cell_with_image.width = Inches(1.2)
    cell_with_text.width = Inches(7.8)

    logo_path = os.path.join(BASE_DIR, '123.png')
    img_paragraph = cell_with_image.paragraphs[0]
    img_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if os.path.exists(logo_path):
        run = img_paragraph.add_run()
        run.add_picture(logo_path, width=Inches(1.00), height=Inches(1.40))
    else:
        # Текстовый логотип-заглушка если файл отсутствует
        run = img_paragraph.add_run('ГеНА')
        run.bold = True
        run.font.name = 'Tahoma'
        run.font.size = Pt(22)
        run.font.color.rgb = RGBColor(148, 52, 54)

    paragraph = cell_with_text.paragraphs[0]
    paragraph.alignment = 1

    current_date = datetime.now()
    month_str_en = current_date.strftime("%B").capitalize()
    month_str = MONTH_TRANSLATIONS_GENITIVE.get(month_str_en, month_str_en)

    if 'Экономическ' in report_type or report_type == 'Экономика':
        _add_header_runs(paragraph, [
            ("Организационно-аналитическое управление\n", 14), ("3 отдел\n", 14),
            ("Санкционное влияние на экономику\n", 16),
            (f"{current_date.day} {month_str} {current_date.year} года\n", 16),
        ])
        time_str = report_time or current_date.strftime('%H:%M')
        run = paragraph.add_run(f"по состоянию на {time_str}\n")
        run.bold = True
        run.font.name = 'Tahoma'
        run.font.size = Pt(16)
    elif 'Обзор' in report_type:
        _add_header_runs(paragraph, [
            ("Организационно-аналитическое управление\n", 14), ("3 отдел\n", 14),
            ("Обзор сетевых СМИ\n", 16),
            (f"{current_date.day} {month_str} {current_date.year} года\n", 16),
            (f"по состоянию на {current_date.strftime('%H:%M')}\n", 16),
        ])
    elif 'ЧП' in report_type:
        _add_header_runs(paragraph, [
            ("Организационно-аналитическое управление\n", 12), ("3 отдел\n", 12),
            ("Сведения о происшествиях в России\n", 16),
            ("по информации в СМИ\n", 16),
            (f"{current_date.day} {month_str} {current_date.year} года\n", 12),
        ])


def _add_toc(doc):
    """Добавляет поле автоматического содержания (TOC) с автообновлением при открытии."""
    # Заголовок «Содержание»
    toc_title = doc.add_paragraph()
    toc_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    toc_title.paragraph_format.space_after = Pt(8)
    run_title = toc_title.add_run('СОДЕРЖАНИЕ')
    run_title.bold = True
    run_title.font.name = 'Times New Roman'
    run_title.font.size = Pt(14)
    run_title.font.color.rgb = RGBColor(148, 54, 52)

    # Поле TOC (обновится при открытии в Word)
    toc_paragraph = doc.add_paragraph()
    run = toc_paragraph.add_run()
    fldChar = OxmlElement('w:fldChar')
    fldChar.set(qn('w:fldCharType'), 'begin')
    fldChar.set(qn('w:dirty'), 'true')
    instrText = OxmlElement('w:instrText')
    instrText.set(qn('xml:space'), 'preserve')
    instrText.text = 'TOC \\o \"1-2\" \\h \\z \\u'
    run._r.append(fldChar)
    run._r.append(instrText)

    fldCharSeparate = OxmlElement('w:fldChar')
    fldCharSeparate.set(qn('w:fldCharType'), 'separate')
    run._r.append(fldCharSeparate)

    # Видимый текст-заглушка между separate и end
    placeholder = OxmlElement('w:r')
    placeholder_text = OxmlElement('w:t')
    placeholder_text.text = '(Обновите содержание: нажмите Ctrl+A, затем F9)'
    placeholder.append(placeholder_text)
    run._r.append(placeholder)

    fldCharEnd = OxmlElement('w:fldChar')
    fldCharEnd.set(qn('w:fldCharType'), 'end')
    run._r.append(fldCharEnd)

    # Включаем автообновление полей при открытии документа
    settings = doc.settings.element
    update_fields = settings.find(qn('w:updateFields'))
    if update_fields is None:
        update_fields = OxmlElement('w:updateFields')
        settings.append(update_fields)
    update_fields.set(qn('w:val'), 'true')


def _add_manual_toc(doc, classified_news, report_type):
    """Добавляет ручное оглавление из известных рубрик (сразу видно без обновления)."""
    rubric_names = []

    if 'Экономическ' in report_type or report_type == 'Экономика':
        for category in RUBRIC_TRANSLATIONS_ECONOMY:
            if category in classified_news and classified_news[category]:
                translated = RUBRIC_TRANSLATIONS_ECONOMY[category]
                count = len(classified_news[category])
                rubric_names.append((translated, count))

    elif 'Обзор' in report_type or report_type == 'Обзор СМИ':
        for group, categories in SMI_GROUPS.items():
            group_count = sum(
                len(classified_news.get(cat, []))
                for cat in categories
            )
            if group_count > 0:
                rubric_names.append((group, group_count))
        for cat in SMI_SEPARATE_CATEGORIES:
            if cat in classified_news and classified_news[cat]:
                rubric_names.append((cat, len(classified_news[cat])))

    elif 'ЧП' in report_type:
        for category, items in classified_news.items():
            if items:
                translated = RUBRIC_TRANSLATIONS_CHP.get(category, category)
                rubric_names.append((translated, len(items)))

    if not rubric_names:
        return

    for name, count in rubric_names:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.left_indent = Inches(0.3)

        run_bullet = p.add_run('▸  ')
        run_bullet.font.name = 'Times New Roman'
        run_bullet.font.size = Pt(11)
        run_bullet.font.color.rgb = RGBColor(148, 54, 52)

        run_name = p.add_run(name)
        run_name.font.name = 'Times New Roman'
        run_name.font.size = Pt(11)
        run_name.bold = True

        run_count = p.add_run(f'  ({count})')
        run_count.font.name = 'Times New Roman'
        run_count.font.size = Pt(10)
        run_count.font.color.rgb = RGBColor(128, 128, 128)


def _add_page_number(doc):
    """Добавляет номера страниц в колонтитул."""
    for section in doc.sections:
        header = section.header
        paragraph = header.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        section.different_first_page_header_footer = True

        run = paragraph.add_run()
        fldChar = OxmlElement('w:fldChar')
        fldChar.set(qn('w:fldCharType'), 'begin')
        instrText = OxmlElement('w:instrText')
        instrText.set(qn('xml:space'), 'preserve')
        instrText.text = "PAGE"
        fldChar2 = OxmlElement('w:fldChar')
        fldChar2.set(qn('w:fldCharType'), 'end')
        run._element.append(fldChar)
        run._element.append(instrText)
        run._element.append(fldChar2)


def _apply_doc_styles(doc):
    """Применяет стили к документу (Heading 1, Heading 2, Normal)."""
    for paragraph in doc.paragraphs:
        if paragraph.style.name == 'Heading 1':
            for run in paragraph.runs:
                run.font.name = 'Times New Roman'
            paragraph.style.font.name = 'Times New Roman'
            paragraph.style.font.size = Pt(17)
            paragraph.paragraph_format.first_line_indent = Inches(0.39)
            paragraph.paragraph_format.alignment = 3
            paragraph.style.font.color.rgb = RGBColor(148, 54, 52)
            paragraph.paragraph_format.keep_together = True
            paragraph.paragraph_format.space_before = Inches(0)
            paragraph.paragraph_format.space_after = Inches(0)

    for paragraph in doc.paragraphs:
        if paragraph.style.name == 'Heading 2':
            for run in paragraph.runs:
                run.font.name = 'Times New Roman'
            paragraph.style.font.name = 'Times New Roman'
            paragraph.style.font.size = Pt(16)
            paragraph.paragraph_format.first_line_indent = Inches(0.39)
            paragraph.paragraph_format.alignment = 3
            paragraph.style.font.color.rgb = RGBColor(0, 0, 0)
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.keep_together = True
            paragraph.style.font.bold = True
            paragraph.paragraph_format.space_after = Inches(0)

    for paragraph in doc.paragraphs:
        if paragraph.style.name == 'Normal':
            paragraph.style.font.name = 'Times New Roman'
            paragraph.style.font.size = Pt(14)
            paragraph.paragraph_format.first_line_indent = Inches(0.39)
            paragraph.paragraph_format.alignment = 3
            paragraph.paragraph_format.line_spacing = 1.5
            paragraph.paragraph_format.widow_control = True
            paragraph.paragraph_format.keep_together = False
            paragraph.paragraph_format.space_after = Inches(0)


def _add_separator(doc):
    """Добавляет тонкую горизонтальную линию-разделитель между новостями."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    pPr = p._element.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), '4')
    bottom.set(qn('w:space'), '1')
    bottom.set(qn('w:color'), 'BFBFBF')
    pBdr.append(bottom)
    pPr.append(pBdr)


def _add_executive_summary(doc, summary_text):
    """Вставляет блок экспертного резюме перед новостями."""
    # Заголовок резюме
    heading = doc.add_heading('Краткое резюме', level=1)
    heading.style.font.name = 'Times New Roman'
    # Боковая акцентная полоса (синяя, чтобы отличалась от рубрик)
    pPr = heading._element.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    left_border = OxmlElement('w:left')
    left_border.set(qn('w:val'), 'single')
    left_border.set(qn('w:sz'), '24')
    left_border.set(qn('w:space'), '8')
    left_border.set(qn('w:color'), '2E5090')
    pBdr.append(left_border)
    pPr.append(pBdr)

    # Фоновая рамка для всего блока резюме
    lines = summary_text.split('\n')
    for line in lines:
        line = line.strip()
        if not line:
            continue

        # Снимаем markdown-разметку заголовков и жирного текста
        # ## Заголовок → Заголовок
        md_heading = re.match(r'^#{1,3}\s+(.*)', line)
        if md_heading:
            line = md_heading.group(1).strip()
        # **текст** или __текст__ → текст (внутри строки)
        line = re.sub(r'\*{1,2}([^*]+)\*{1,2}', r'\1', line)
        line = re.sub(r'_{1,2}([^_]+)_{1,2}', r'\1', line)

        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Inches(0.39)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.3

        # Подзаголовки (строки заканчивающиеся на «:» или начинающиеся с цифры и точки)
        is_sub_heading = (
            line.endswith(':') or
            (len(line) < 80 and line[0].isdigit() and '.' in line[:3]) or
            line.startswith('КЛЮЧЕВЫЕ') or line.startswith('НА ЧТО') or
            line.startswith('ЭКСПЕРТНЫЙ') or line.startswith('Ключевые') or
            line.startswith('На что') or line.startswith('Экспертный') or
            bool(md_heading)
        )
        # Маркеры списка
        is_bullet = line.startswith('•') or line.startswith('-') or line.startswith('—')

        if is_sub_heading:
            run = p.add_run(line)
            run.bold = True
            run.font.name = 'Times New Roman'
            run.font.size = Pt(12)
            run.font.color.rgb = RGBColor(46, 80, 144)
        elif is_bullet:
            p.paragraph_format.left_indent = Inches(0.2)
            run = p.add_run(line)
            run.font.name = 'Times New Roman'
            run.font.size = Pt(12)
        else:
            run = p.add_run(line)
            run.font.name = 'Times New Roman'
            run.font.size = Pt(12)

    # Разделитель после резюме
    _add_separator(doc)
    doc.add_paragraph()


def _add_rubric_heading(doc, title, news_count=None):
    """Добавляет заголовок рубрики с цветной боковой полосой и счётчиком новостей."""
    heading = doc.add_heading(title, level=1)
    heading.style.font.name = 'Times New Roman'

    # Боковая цветная полоса слева (бордюр)
    pPr = heading._element.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    left_border = OxmlElement('w:left')
    left_border.set(qn('w:val'), 'single')
    left_border.set(qn('w:sz'), '24')
    left_border.set(qn('w:space'), '8')
    left_border.set(qn('w:color'), '943436')
    pBdr.append(left_border)
    pPr.append(pBdr)

    if news_count is not None:
        count_p = doc.add_paragraph()
        count_p.paragraph_format.space_before = Pt(0)
        count_p.paragraph_format.space_after = Pt(6)
        run = count_p.add_run(f'  Новостей в разделе: {news_count}')
        run.font.name = 'Times New Roman'
        run.font.size = Pt(10)
        run.font.color.rgb = RGBColor(128, 128, 128)
        run.italic = True

    return heading


def _add_news_to_doc(doc, title, text, source, pdate, is_last=False):
    """Добавляет одну новость в документ."""
    title = normalize_caption(title)
    text = _clean_news_text(text)
    date_str = _format_date(pdate)

    # Заголовок новости — только суть, без метаданных
    news_heading = doc.add_heading(title, level=2)
    news_heading.style.font.name = 'Times New Roman'

    # Строка метаданных: источник и дата — мелким серым курсивом
    meta_p = doc.add_paragraph()
    meta_p.paragraph_format.space_before = Pt(0)
    meta_p.paragraph_format.space_after = Pt(4)
    meta_p.paragraph_format.first_line_indent = Inches(0.39)
    meta_run = meta_p.add_run(f'{source}  •  {date_str}')
    meta_run.font.name = 'Times New Roman'
    meta_run.font.size = Pt(10)
    meta_run.font.color.rgb = RGBColor(128, 128, 128)
    meta_run.italic = True

    paragraphs = _split_to_paragraphs(text)
    for para in paragraphs:
        news_paragraph = doc.add_paragraph(para)
        news_paragraph.paragraph_format.first_line_indent = Inches(0.39)
        news_paragraph.style.font.name = 'Times New Roman'

    if not is_last:
        _add_separator(doc)


def generate_report_docx(classified_news, report_type, executive_summary=None):
    """
    Генерирует полноценный .docx отчёт с рубриками.
    executive_summary — текст краткого резюме (опционально).
    Возвращает BytesIO.
    """
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.5)

    report_time = None
    match = re.search(r"(\d{2}-\d{2})", report_type)
    if match:
        report_time = match.group(1).replace("-", ":")

    _add_doc_header(doc, report_type, report_time)
    _add_toc(doc)
    doc.add_page_break()

    # Экспертное резюме (если есть) — перед новостями
    if executive_summary:
        _add_executive_summary(doc, executive_summary)

    if 'Экономическ' in report_type or report_type == 'Экономика':
        for category in RUBRIC_TRANSLATIONS_ECONOMY:
            if category in classified_news and classified_news[category]:
                translated = RUBRIC_TRANSLATIONS_ECONOMY[category]
                items = classified_news[category]
                _add_rubric_heading(doc, translated, news_count=len(items))
                for i, (title, text, source, pdate) in enumerate(items):
                    _add_news_to_doc(doc, title, text, source, pdate,
                                     is_last=(i == len(items) - 1))

    elif 'Обзор' in report_type or report_type == 'Обзор СМИ':
        for group, categories in SMI_GROUPS.items():
            group_news = []
            for cat in categories:
                if cat in classified_news and classified_news[cat]:
                    group_news.extend(classified_news[cat])
            if group_news:
                _add_rubric_heading(doc, group, news_count=len(group_news))
                for cat in categories:
                    if cat in classified_news and classified_news[cat]:
                        items = classified_news[cat]
                        sub_heading = doc.add_heading(cat, level=1)
                        sub_heading.style.font.name = 'Times New Roman'
                        for i, (title, text, source, pdate) in enumerate(items):
                            _add_news_to_doc(doc, title, text, source, pdate,
                                             is_last=(i == len(items) - 1))

        for cat in SMI_SEPARATE_CATEGORIES:
            if cat in classified_news and classified_news[cat]:
                items = classified_news[cat]
                _add_rubric_heading(doc, cat, news_count=len(items))
                for i, (title, text, source, pdate) in enumerate(items):
                    _add_news_to_doc(doc, title, text, source, pdate,
                                     is_last=(i == len(items) - 1))

    elif 'ЧП' in report_type:
        for category, news_items_list in classified_news.items():
            if news_items_list:
                translated = RUBRIC_TRANSLATIONS_CHP.get(category, category)
                _add_rubric_heading(doc, translated, news_count=len(news_items_list))
                for i, (title, text, source, pdate) in enumerate(news_items_list):
                    _add_news_to_doc(doc, title, text, source, pdate,
                                     is_last=(i == len(news_items_list) - 1))

    _apply_doc_styles(doc)

    # Итоговый блок
    total_news = sum(len(items) for items in classified_news.values())
    total_rubrics = len([k for k, v in classified_news.items() if v])

    _add_separator(doc)
    summary_p = doc.add_paragraph()
    summary_p.paragraph_format.space_before = Pt(12)
    summary_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    summary_run = summary_p.add_run(
        f'Всего новостей: {total_news}  •  Рубрик: {total_rubrics}'
    )
    summary_run.font.name = 'Times New Roman'
    summary_run.font.size = Pt(10)
    summary_run.font.color.rgb = RGBColor(128, 128, 128)

    p_end = doc.add_paragraph()
    p_end.paragraph_format.space_before = Pt(4)
    run_end = p_end.add_run('Орфография и стилистика оригиналов сохранены')
    run_end.italic = True
    run_end.font.name = 'Times New Roman'
    run_end.font.size = Pt(9)
    run_end.font.color.rgb = RGBColor(160, 160, 160)
    p_end.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    _add_page_number(doc)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def generate_simple_docx(news_items, report_type):
    """Простой экспорт (без рубрикации) — фоллбэк."""
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.5)

    _add_doc_header(doc, report_type)
    doc.add_page_break()

    for i, item in enumerate(news_items):
        title = item.get('caption', '')
        text = item.get('text', '') or ''
        source = item.get('source_name', '')
        pdate = item.get('pub_date', '')
        _add_news_to_doc(doc, title, text, source, pdate,
                         is_last=(i == len(news_items) - 1))

    _apply_doc_styles(doc)

    p_end = doc.add_paragraph()
    p_end.add_run('Орфография и стилистика оригиналов сохранены').italic = True
    p_end.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    _add_page_number(doc)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf
