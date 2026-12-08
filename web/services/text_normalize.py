"""Нормализация текстов новостей.

Некоторые парсеры отдают заголовки/текст в «кракозябрах»: UTF-8 байты
были прочитаны как MacRoman/CP1251/CP1252. Функции ниже аккуратно
пробуют обратное преобразование и возвращают исправленный текст только
если он действительно стал похож на русский.
"""

from __future__ import annotations

import html
import re

# Символы, которые почти не встречаются в нормальном русском заголовке,
# но характерны для mojibake.
_MOJIBAKE_RE = re.compile(r"[–—∏Ω∫ÃÐÑâ€œ€�]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")
_MULTILINE_RE = re.compile(r"\n{3,}")

_CANDIDATE_ENCODINGS = (
    "mac_roman",
    "cp1251",
    "cp1252",
    "latin1",
    "cp866",
    "koi8_r",
    "cp1250",
    "iso8859_5",
)


def has_bad_encoding(text: str | None) -> bool:
    """Есть ли в строке явные признаки mojibake."""
    return bool(text and _MOJIBAKE_RE.search(str(text)))


def _score(text: str) -> float:
    """Насколько строка похожа на нормальный русский текст."""
    if not text:
        return -1000.0
    cyrillic = len(_CYRILLIC_RE.findall(text))
    letters = sum(1 for ch in text if ch.isalpha())
    bad = len(_MOJIBAKE_RE.findall(text))
    replacement = text.count("\ufffd")
    # Классическая ошибка «UTF-8 прочитан как CP1251» даёт много пар
    # вида «Р°», «С‚». В нормальном русском таких пар заметно меньше.
    classic_pairs = len(re.findall(r"[РС][\u0400-\u04FF\u201a-\u203a]", text))
    pair_ratio = classic_pairs / max(len(text), 1)
    return (
        cyrillic * 4.0
        + letters
        - bad * 8.0
        - replacement * 20.0
        - max(0.0, pair_ratio - 0.22) * 1200.0
    )


def _fix_mixed_macroman(text: str) -> str | None:
    """Починить смешанный случай: MacRoman-мусор + нормальные тире.

    Пример: «¬´–í–∏–∑–∞–≤–∏ —Å –º–∏—Ä–æ–º¬ª» — это UTF-8,
    прочитанный как MacRoman, но тире между словами уже нормальные.
    Разбиваем по тире с пробелами и чиним только «грязные» куски.
    """
    parts = re.split(r'(\s[–—−]\s)', text)
    changed = False
    for index, part in enumerate(parts):
        if re.fullmatch(r'\s[–—−]\s', part):
            continue
        if not part or not has_bad_encoding(part):
            continue
        candidate = _try_candidate(part, 'mac_roman', 'utf-8')
        if not candidate:
            continue
        if has_bad_encoding(candidate):
            continue
        if _score(candidate) > _score(part) or (
            not _MOJIBAKE_RE.search(candidate) and _MOJIBAKE_RE.search(part)
        ):
            parts[index] = candidate
            changed = True
    result = ''.join(parts).replace('¬´', '«').replace('¬ª', '»')
    return result if changed and result != text else None


def _try_candidate(text: str, source_encoding: str, target_encoding: str) -> str | None:
    try:
        raw = text.encode(source_encoding)
    except (UnicodeEncodeError, LookupError):
        return None
    try:
        return raw.decode(target_encoding)
    except (UnicodeDecodeError, LookupError):
        return None


def fix_mojibake(value: str | None) -> str:
    """Починить кракозябры, если это возможно.

    Алгоритм не трогает нормальные строки и строки без явных маркеров.
    Для подозрительных строк перебирает несколько кодировок и выбирает
    вариант с максимальным количеством кириллицы и минимумом мусора.
    """
    text = str(value or "")
    if not text or not has_bad_encoding(text):
        return text

    best = text
    best_score = _score(text)

    for source_encoding in _CANDIDATE_ENCODINGS:
        candidate = _try_candidate(text, source_encoding, "utf-8")
        if not candidate or candidate == text:
            continue
        candidate = html.unescape(candidate)
        score = _score(candidate)
        if score > best_score:
            best = candidate
            best_score = score

    mixed = _fix_mixed_macroman(text)
    if mixed:
        mixed = html.unescape(mixed)
        score = _score(mixed)
        if score > best_score:
            best = mixed
            best_score = score

    return best if best_score > _score(text) + 8 else text


def normalize_caption(value: str | None) -> str:
    """Заголовок: чиним кодировку и убираем лишние пробелы."""
    text = fix_mojibake(value)
    text = html.unescape(text)
    text = text.replace("\r", " ").replace("\n", " ")
    text = _MULTISPACE_RE.sub(" ", text)
    return text.strip()


def normalize_news_text(value: str | None) -> str:
    """Текст новости: чиним кодировку, HTML и переводы строк."""
    text = fix_mojibake(value)
    text = html.unescape(text)

    # Простые HTML-абзацы и переносы.
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n\n", text)
    text = _HTML_TAG_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = _MULTILINE_RE.sub("\n\n", text)
    return text.strip()
