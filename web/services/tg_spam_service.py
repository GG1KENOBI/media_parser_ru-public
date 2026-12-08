"""Быстрый фильтр мусорных Telegram-постов.

Первый слой — правила. Он не требует модели, работает на каждом посте при
синхронизации и отделяет явную рекламу/скам от обычных новостей. Модель
(LLM/ruBERT) можно подключить следующим слоем, не меняя схему БД.
"""

from __future__ import annotations

import re
from datetime import datetime

# Высокий порог для автоскрытия: лучше отправить в review, чем потерять новость.
SPAM_THRESHOLD = 0.80
REVIEW_THRESHOLD = 0.40

_URL_RE = re.compile(r'https?://\S+|(?:www\.)?t\.me/\S+|telegram\.me/\S+', re.I)
_EMOJI_RE = re.compile(
    '[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+'
)

# Явные признаки скама/навязчивого заработка.
_STRONG_SCAM_RE = re.compile(
    r'(?:'
    r'заработ(?:ок|ать|аю|аем)|пассивн\w*\s+доход|'
    r'без\s+опыта|удаленн\w*\s+(?:работ|заработ|деятель)|'
    r'пиши(?:те)?\s+в\s+(?:лс|личк|личные)|'
    r'в\s+личные\s+сообщения|\+\s*в\s+лс|'
    r'казино|1xbet|букмекер\w*|'
    r'ставки\s+на\s+(?:спорт|футбол|хоккей)|'
    r'интим\w*\s+(?:услуг|массаж|знакомств)'
    r')',
    re.I,
)

# Тематические слова: сами по себе не спам, только усиливают картину.
_WEAK_SCAM_RE = re.compile(
    r'(?:'
    r'инвестиц\w*|крипт\w*|биткоин|доход\w*|'
    r'партнерств\w*|удаленн\w*|заработн\w*'
    r')',
    re.I,
)

# Явная реклама/призыв.
_STRONG_PROMO_RE = re.compile(
    r'(?:'
    r'подпис(?:ывай(?:те)?сь|итесь|шись)|'
    r'переходи(?:те)?\s+по\s+ссылке|'
    r'вступай(?:те)?\s+в\s+(?:канал|чат|группу)|'
    r'розыгрыш|промокод|распродаж|скидк'
    r')',
    re.I,
)

# Слабая реклама/самопиар: в новостях встречается постоянно, поэтому низкий вес.
_WEAK_PROMO_RE = re.compile(
    r'(?:реклам\w*|наш\s+канал|читай(?:те)?\s+нас|конкурс|приз\b)',
    re.I,
)

_CLICKBAIT_RE = re.compile(
    r'(?:шок|вы\s+не\s+поверите|это\s+нужно\s+знать|все\s+скрывают|'
    r'срочно\s+узнай|только\s+сегодня)',
    re.I,
)

_CJK_RE = re.compile(r'[\u3400-\u9fff\uf900-\ufaff]')

# Явный призыв к действию: в длинной новости его обычно нет.
_CTA_RE = re.compile(
    r'(?:'
    r'пиши(?:те)?\s+в\s+(?:лс|личк|личные)|'
    r'в\s+личные\s+сообщения|\+\s*в\s+лс|'
    r'переходи(?:те)?\s+по\s+ссылке|'
    r'подпис(?:ывай(?:те)?сь|итесь|шись)|'
    r'вступай(?:те)?\s+в|'
    r'остав(?:ь|ьте)\s+заявку|закажи(?:те)?'
    r')',
    re.I,
)

_HOMOGLYPHS = str.maketrans({
    'a': 'а', 'e': 'е', 'o': 'о', 'p': 'р', 'c': 'с',
    'x': 'х', 'y': 'у', 'k': 'к', 'm': 'м', 't': 'т',
    'A': 'А', 'E': 'Е', 'O': 'О', 'P': 'Р', 'C': 'С',
    'X': 'Х', 'Y': 'У', 'K': 'К', 'M': 'М', 'T': 'Т',
})


def _normalize(text: str) -> str:
    text = (text or '').translate(_HOMOGLYPHS).lower()
    text = re.sub(r'\s+', ' ', text)
    # схлопываем «приииивет» и «п.р.и.в.е.т.»
    text = re.sub(r'([а-яa-z])\1{2,}', r'\1\1', text)
    text = re.sub(r'(?<=\w)\.(?=\w)', '', text)
    return text.strip()


def _letters(text: str) -> int:
    return len(re.findall(r'[а-яa-z]', text, re.I))


def score_text(text: str, channel_username: str | None = None) -> dict:
    """Оценить пост правилами.

    Возвращает:
      score  — 0..1
      label  — clean | review | spam
      reasons — список сработавших правил
    """
    original = (text or '').strip()
    links = _URL_RE.findall(original)
    without_links = _URL_RE.sub(' ', original)
    normalized = _normalize(without_links)
    reasons: list[str] = []
    score = 0.0

    letters = _letters(normalized)
    emojis = len(_EMOJI_RE.findall(original))
    upper = sum(1 for ch in original if ch.isupper())
    alpha = sum(1 for ch in original if ch.isalpha())
    upper_ratio = upper / alpha if alpha else 0

    if letters == 0:
        if _CJK_RE.search(original) or '\ufffd' in original:
            return {
                'score': 0.5,
                'label': 'review',
                'reasons': ['похоже на битую кодировку/иероглифы'],
            }
        return {
            'score': 1.0 if links or emojis else 0.9,
            'label': 'spam',
            'reasons': ['нет текста: только ссылки/эмодзи'],
        }

    strong_scam = set(_STRONG_SCAM_RE.findall(normalized))
    weak_scam = set(_WEAK_SCAM_RE.findall(normalized))
    strong_promo = set(_STRONG_PROMO_RE.findall(normalized))
    weak_promo = set(_WEAK_PROMO_RE.findall(normalized))
    clickbait = set(_CLICKBAIT_RE.findall(normalized))
    has_cta = bool(_CTA_RE.search(normalized))

    if strong_scam:
        score += 0.60
        reasons.append('скам/заработок: ' + ', '.join(sorted(strong_scam)[:3]))
        if len(strong_scam) >= 2:
            score += 0.20
            reasons.append('несколько скам-маркеров')
    if weak_scam:
        score += min(0.30, 0.15 * len(weak_scam))
        reasons.append('скам-контекст: ' + ', '.join(sorted(weak_scam)[:3]))

    if strong_promo:
        score += 0.35
        reasons.append('реклама/призыв: ' + ', '.join(sorted(strong_promo)[:3]))
        if len(strong_promo) >= 2:
            score += 0.10
            reasons.append('несколько рекламных маркеров')
    if weak_promo:
        score += min(0.20, 0.10 * len(weak_promo))
        reasons.append('упоминание рекламы: ' + ', '.join(sorted(weak_promo)[:3]))

    if clickbait:
        score += 0.10
        reasons.append('кликбейт')

    if len(links) >= 2:
        score += 0.15
        reasons.append('несколько ссылок')
    elif len(links) == 1 and letters < 40:
        score += 0.20
        reasons.append('короткий текст со ссылкой')

    if strong_scam and links:
        score += 0.10
        reasons.append('скам + ссылка')
    if emojis >= 5:
        score += 0.05
        reasons.append('много эмодзи')
    if upper_ratio > 0.65 and alpha >= 20:
        score += 0.10
        reasons.append('текст капсом')
    if original.count('!') >= 3:
        score += 0.05
        reasons.append('много восклицательных знаков')

    # Длинный текст без прямого призыва — это почти всегда новость/статья,
    # а не рекламный пост. Оставляем максимум review, чтобы не терять новости.
    if len(original) > 400 and not has_cta:
        if score > 0.45:
            reasons.append('длинный текст без призыва: понижено до review')
        score = min(score, 0.45)

    score = round(min(score, 1.0), 3)
    if score >= SPAM_THRESHOLD:
        label = 'spam'
    elif score >= REVIEW_THRESHOLD:
        label = 'review'
    else:
        label = 'clean'
    return {'score': score, 'label': label, 'reasons': reasons}


def apply_to_post(post) -> None:
    """Проставить spam-поля ORM-объекту TgPost."""
    result = score_text(post.text or post.title or '', post.channel_username)
    post.spam_score = result['score']
    post.spam_label = result['label']
    post.spam_reasons = '; '.join(result['reasons'])[:1000] if result['reasons'] else ''
    post.spam_checked_at = datetime.utcnow()
