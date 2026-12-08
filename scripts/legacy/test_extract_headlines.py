"""
Тестовый скрипт: извлечение заголовков из DOCX-сводок.
Показывает что будет извлечено при переиндексации — БЕЗ эмбеддингов.

Использование:
    # Показать заголовки из одного файла:
    python test_extract_headlines.py "путь/к/файлу.docx"

    # Показать структуру файла (все абзацы с метаданными):
    python test_extract_headlines.py --raw "путь/к/файлу.docx"

    # Обработать директорию (показать статистику):
    python test_extract_headlines.py --dir "путь/к/папке"

    # Обработать директорию и показать ВСЕ заголовки:
    python test_extract_headlines.py --dir "путь/к/папке" --verbose

    # По умолчанию: берёт путь из конфига (NETWORK_SHARE_BASE)
    python test_extract_headlines.py --dir
"""

import os
import re
import sys
from docx import Document as DocxDocument

# ─── Регулярка для заголовков ──────────────────────────────────
# Настоящий заголовок из сводки: «Текст (Источник, дата/время)»
# Примеры:
#   Житель Прикамья осужден за контрабанду леса (Коммерсантъ, 10:03)
#   ФСБ пресекла подготовку теракта (Российская Газета, 10:18)
#   Движение Кольцевой линии приостанавливали (Russia Today, 01-10-2025 10:23:00)
#   Центробанк впервые оценил ... (РБК, 03-10-2025 17:32:00)
#   Турецкая Ant Yapi подала иск ... (Interfax, 2025-03-10 11:45:00)
#   Золото подорожало ... (РБК, 18.04)
#   Глава ЦБ заявила ... (ТАСС, 18.04.2022)

HEADLINE_SOURCE_RE = re.compile(
    r'\([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+,\s*\d{1,4}[\-:./]\d{2}'
)

# ─── Детект типа файла ─────────────────────────────────────────
def detect_report_type(filename):
    fname_lower = filename.lower()
    if 'чп' in fname_lower or 'чс' in fname_lower or 'происшеств' in fname_lower:
        return 'ЧП'
    if 'обзор' in fname_lower or 'сми' in fname_lower:
        return 'Обзор СМИ'
    if 'эконом' in fname_lower:
        return 'Экономика'
    return 'Экономика'


def extract_date_from_path(filepath):
    match = re.search(r'(\d{2}\.\d{2}\.\d{4})', filepath)
    return match.group(1) if match else ''


# ─── Извлечение заголовков ─────────────────────────────────────
def extract_headlines(filepath):
    """
    Извлекает заголовки новостей из DOCX-файла.
    Возвращает list of dict с полями: headline, rubric, source.
    """
    try:
        doc = DocxDocument(filepath)
    except Exception as e:
        print(f"  ❌ Не удалось открыть: {e}")
        return []

    entries = []
    current_rubric = ''
    skipped_reasons = {}  # для отладки
    seen_headlines = set()  # для дедупликации

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        style_name = (para.style.name or '').lower() if para.style else ''

        # Пропускаем записи из оглавления (TOC)
        if 'toc' in style_name:
            continue

        # Пропускаем служебные строки (ДО проверки heading, иначе попадут в рубрику)
        text_lower = text.lower()
        if any(skip in text_lower for skip in [
            'по состоянию на', 'подготовлено', 'утверждаю',
            'оглавление', 'содержание', 'стр.',
            'негативной информации', 'не выявлено',
            'а н а л и з', 'а  н  а  л  и  з',
            'орфография и стилистика',
            'реализации на основе материалов',
        ]):
            skipped_reasons[text[:100]] = 'служебная строка'
            continue

        # Определяем заголовки (heading стиль или весь текст жирный)
        is_heading = False
        if 'heading' in style_name:
            is_heading = True
        elif len(text) < 200 and para.runs and all(r.bold for r in para.runs if r.text.strip()):
            is_heading = True

        # Заголовки секций → запоминаем как рубрику (даже короткие: «ТЭК», «ОПК»)
        if is_heading and len(text) < 200 and not HEADLINE_SOURCE_RE.search(text):
            # Убираем номера страниц из рубрики ("Кредитно-финансовая сфера 3" → "...сфера")
            current_rubric = re.sub(r'\s+\d+$', '', text).strip()
            continue

        # Короткие НЕ-заголовки пропускаем
        if len(text) < 5:
            continue

        # Главный фильтр: ищем паттерн «(Источник, дата/время)»
        if HEADLINE_SOURCE_RE.search(text):
            # Извлекаем источник из скобок
            source_match = re.search(
                r'\(([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+),\s*\d',
                text
            )
            source = source_match.group(1).strip() if source_match else ''

            # Извлекаем чистый заголовок (до скобок с источником)
            clean_headline = re.sub(
                r'\s*\([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+,\s*\d[^)]*\)\s*$',
                '', text
            ).strip()

            # Дедупликация по чистому заголовку
            dedup_key = clean_headline.lower()
            if dedup_key in seen_headlines:
                skipped_reasons[text[:100]] = 'дубликат'
                continue
            seen_headlines.add(dedup_key)

            entries.append({
                'headline': text,           # Полный текст как в документе
                'clean_headline': clean_headline,  # Без "(Источник, время)"
                'rubric': current_rubric,
                'source': source,
            })
        else:
            skipped_reasons[text[:100]] = 'нет паттерна (Источник, время)'

    return entries, skipped_reasons


# ─── Режим: сырой вывод ───────────────────────────────────────
def show_raw(filepath):
    """Показывает ВСЕ абзацы файла с метаданными — для отладки."""
    print(f"\n📄 Структура файла: {os.path.basename(filepath)}")
    print("=" * 80)

    try:
        doc = DocxDocument(filepath)
    except Exception as e:
        print(f"  ❌ {e}")
        return

    for i, para in enumerate(doc.paragraphs):
        text = para.text.strip()
        if not text:
            continue

        style = (para.style.name if para.style else '?')
        is_bold = bool(para.runs and all(r.bold for r in para.runs if r.text.strip()))
        has_source = bool(HEADLINE_SOURCE_RE.search(text))

        markers = []
        if 'toc' in style.lower():
            markers.append('TOC')
        if 'heading' in style.lower():
            markers.append('H')
        if is_bold:
            markers.append('B')
        if has_source:
            markers.append('✓SRC')

        flags = ' '.join(markers) if markers else ''
        print(f"  [{i:3d}] [{style:20s}] [{flags:14s}] {text[:120]}")

    print()


# ─── Режим: один файл ─────────────────────────────────────────
def show_file(filepath):
    """Показывает извлечённые заголовки из одного файла."""
    fname = os.path.basename(filepath)
    report_type = detect_report_type(fname)
    report_date = extract_date_from_path(filepath)

    print(f"\n📄 {fname}")
    print(f"   Тип: {report_type}  |  Дата: {report_date or '?'}")
    print("-" * 70)

    entries, skipped = extract_headlines(filepath)

    if not entries:
        print("   ⚠️ Заголовков не найдено!")
        if skipped:
            # Группируем пропуски по причинам
            by_reason = {}
            for text, reason in skipped.items():
                by_reason.setdefault(reason, []).append(text)
            for reason, texts in by_reason.items():
                print(f"   Пропущено ({reason}): {len(texts)}")
            # Показываем примеры
            no_pattern = by_reason.get('нет паттерна (Источник, время)', [])
            for text in no_pattern[:10]:
                print(f"     ❌ {text}")
        return 0

    # Группируем по рубрикам
    rubrics = {}
    for e in entries:
        r = e['rubric'] or '(без рубрики)'
        rubrics.setdefault(r, []).append(e)

    for rubric, items in rubrics.items():
        print(f"\n   📁 {rubric} ({len(items)} новостей)")
        for item in items:
            src = item['source']
            print(f"      ✅ {item['clean_headline'][:80]}")
            if src:
                print(f"         Источник: {src}")

    n_dupes = sum(1 for r in skipped.values() if r == 'дубликат')
    print(f"\n   ИТОГО: {len(entries)} заголовков, {len(rubrics)} рубрик")
    if n_dupes:
        print(f"   Дубликатов убрано: {n_dupes}")
    if skipped:
        print(f"   Пропущено всего: {len(skipped)} записей")

    return len(entries)


# ─── Режим: директория ────────────────────────────────────────
def show_dir(dirpath, verbose=False, limit=None):
    """Обрабатывает все DOCX в директории."""
    print(f"\n📂 Сканирование: {dirpath}")
    print("=" * 70)

    if not os.path.exists(dirpath):
        print(f"  ❌ Путь не найден: {dirpath}")
        return

    # Собираем все docx
    docx_files = []
    for root, dirs, files in os.walk(dirpath):
        for fname in files:
            if fname.lower().endswith('.docx') and not fname.startswith('~$'):
                docx_files.append(os.path.join(root, fname))

    total_files = len(docx_files)
    print(f"  Найдено DOCX-файлов: {total_files}")

    if limit:
        docx_files = docx_files[:limit]
        print(f"  (ограничено до {limit} файлов)")

    total_headlines = 0
    total_skipped = 0
    files_with_zero = 0
    by_type = {'ЧП': 0, 'Экономика': 0, 'Обзор СМИ': 0}
    sample_headlines = []

    for idx, fpath in enumerate(docx_files):
        fname = os.path.basename(fpath)
        report_type = detect_report_type(fname)

        if verbose:
            print(f"\n{'─' * 50}")
            show_file(fpath)
        else:
            entries, skipped = extract_headlines(fpath)
            n = len(entries)
            total_headlines += n
            total_skipped += len(skipped)

            if n == 0:
                files_with_zero += 1
            else:
                by_type[report_type] = by_type.get(report_type, 0) + n

            # Собираем примеры
            if n > 0 and len(sample_headlines) < 5:
                sample_headlines.append((fname, entries[0]['headline'][:80]))

            if (idx + 1) % 50 == 0:
                print(f"  ... обработано {idx + 1}/{len(docx_files)} файлов ({total_headlines} заголовков)")

    if not verbose:
        print(f"\n{'=' * 70}")
        print(f"  📊 РЕЗУЛЬТАТЫ")
        print(f"  {'─' * 40}")
        print(f"  Файлов обработано:   {len(docx_files)}")
        print(f"  Заголовков найдено:  {total_headlines}")
        print(f"  Записей пропущено:   {total_skipped}")
        print(f"  Файлов без заголовков: {files_with_zero}")
        print(f"\n  По типам:")
        for rt, cnt in sorted(by_type.items(), key=lambda x: -x[1]):
            print(f"    {rt}: {cnt}")

        if sample_headlines:
            print(f"\n  Примеры заголовков:")
            for fname, headline in sample_headlines:
                print(f"    [{fname[:30]}] {headline}")

    print()


# ─── Main ──────────────────────────────────────────────────────
if __name__ == '__main__':
    args = sys.argv[1:]

    if not args:
        print(__doc__)
        sys.exit(0)

    if args[0] == '--raw' and len(args) > 1:
        show_raw(args[1])

    elif args[0] == '--dir':
        path = args[1] if len(args) > 1 else r"\\192.168.10.252\Public\!СВОДКИ\CC"
        verbose = '--verbose' in args
        limit_arg = None
        for a in args:
            if a.startswith('--limit='):
                limit_arg = int(a.split('=')[1])
        show_dir(path, verbose=verbose, limit=limit_arg)

    elif os.path.isfile(args[0]):
        show_file(args[0])

    elif os.path.isdir(args[0]):
        verbose = '--verbose' in args
        show_dir(args[0], verbose=verbose)

    else:
        # Может быть путь к файлу как первый аргумент
        if os.path.exists(args[0]):
            show_file(args[0])
        else:
            print(f"❌ Файл не найден: {args[0]}")
            print(__doc__)
