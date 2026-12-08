"""
GeNA Web — веб-версия АРМ для подготовки информационных сводок.
Двухэтапная классификация: локальные ML-модели (pickle) → опциональный LLM-фильтр.
Формирование отчётов в .docx точь-в-точь как в uishka.py.
Flask + PostgreSQL + python-docx + scikit-learn.
"""

import os
import re
import json
import pickle
import warnings
import traceback
import subprocess
from datetime import datetime, timedelta
from io import BytesIO

from flask import (
    Flask, render_template, request, jsonify, send_file, session, redirect, url_for
)
import psycopg2
from psycopg2.extras import RealDictCursor
import requests as http_requests

# ─── Конфигурация ──────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = os.urandom(24)

DB_CONFIG = {
    "host": os.environ.get("GENA_DB_HOST", "192.168.10.125"),
    "database": os.environ.get("GENA_DB_NAME", "GENA_DB"),
    "user": os.environ.get("GENA_DB_USER", "admin1"),
    "password": os.environ.get("GENA_DB_PASS", ""),
    "port": int(os.environ.get("GENA_DB_PORT", 5432)),
}

LLM_URL = os.environ.get("LLM_URL", "http://192.168.10.125:8080/v1/chat/completions")

# Сетевой путь для сохранения отчётов (как в uishka.py)
NETWORK_SHARE_BASE = os.environ.get(
    "REPORT_SHARE_PATH",
    r"\\192.168.10.252\Public\!СВОДКИ\CC"
)
NETWORK_SHARE_USER = os.environ.get("REPORT_SHARE_USER", "Администратор")
NETWORK_SHARE_PASS = os.environ.get("REPORT_SHARE_PASS", "")

# ─── Пути к моделям (относительно корня проекта, рядом с uishka.py) ──
# На Windows: C:\Users\user\Desktop\media_parser_ru-main\models\...
# Определяем базовый путь — на уровень выше от web/
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

MODEL_PATHS = {
    # Этап 1: бинарная классификация (важно / не важно)
    'models':     os.path.join(BASE_DIR, 'models'),        # Экономика
    'modelsCHP':  os.path.join(BASE_DIR, 'modelsCHP'),      # ЧП
    'modelsSMI':  os.path.join(BASE_DIR, 'modelsSMI'),      # Обзор СМИ
    # Этап 2: категоризация по рубрикам (для отчёта)
    'models_clf2':     os.path.join(BASE_DIR, 'models_clf2'),     # Экономика → рубрики
    'modelsCHP_clf2':  os.path.join(BASE_DIR, 'modelsCHP_clf2'),  # ЧП → рубрики
    'modelsSMI_clf2':  os.path.join(BASE_DIR, 'modelsSMI_clf2'),  # Обзор СМИ → рубрики
}

# ─── Рубрики для второго этапа классификации ───────────────────
RUBRICS_ECONOMY = ['Акции', 'Иное', 'Российская экономика', 'Санкции']

RUBRICS_SMI = [
    'Авиастроение', 'Авиатранспорт', 'Автомобильный транспорт', 'Арктика',
    'Атомная промышленность', 'Борьба с терроризмом', 'Бюджетные средства',
    'Вопросы ВПК и космической промышленности', 'ВПК', 'Выборы',
    'Деятельность иностранных спецслужб', 'Деятельность органов государственной власти',
    'Добывающая промышленность', 'ЖД транспорт', 'Законодательная деятельность',
    'Информационное противоборство', 'Иные значимые предприятия',
    'Иные значимые сообщения', 'Иные страны',
    'Кадровые распоряжения Правительства РФ', 'Компрометирующие материалы',
    'Коррупционные проявления', 'Космическая отрасль',
    'Крупные инвестиционные проекты', 'Крым', 'Материалы в отношении ФСБ',
    'Обзор зарубежных СМИ', 'Речной морской транспорт',
    'Санкционная политика стран запада', 'Сирия', 'Социальная напряженность',
    'Страны БРИКС, АТЭС', 'Страны СНГ, ЕАЭС', 'Судостроение',
    'Транспортная инфраструктура', 'Турция', 'ТЭК', 'Украина',
    'Финансово-банковская сфера',
]

RUBRICS_CHP = [
    'Реализации на основе материалов ФСБ', 'Прочие ЧП',
    'Происшествия на авиационном транспорте', 'Прочие криминальные проявления',
    'Происшествия на объектах промышленности', 'Пожары',
    'Террористические проявления',
    'Происшествия на приграничных с Украиной территориях',
    'Происшествия на автомобильном транспорте', 'Коррупция',
    'Происшествия на объектах коммунального хозяйства',
    'Происшествия на железнодорожном транспорте', 'Борьба с наркотиками',
    'Экономические события', 'Экологическая обстановка',
    'Происшествия на водном транспорте',
    'Происшествия, связанные с беспилотными летательными аппаратами',
    'Происшествия на объектах транспортной инфраструктуры',
    'Паводковая обстановка', 'Социальная напряженность',
    'Эпидемиологическая обстановка', 'Резонансные события',
    'Протестное движение', 'Контрабанда стратегических ресурсов и материалов',
    'Информационное противоборство',
]

# Группы рубрик для «Обзор СМИ» — повторяют логику create_report в uishka.py
SMI_GROUPS = {
    'Кредитно-финансовая сфера': [
        'Финансово-банковская сфера', 'Бюджетные средства',
        'Крупные инвестиционные проекты',
        'Деятельность органов государственной власти',
    ],
    'Вопросы ВПК и космической промышленности': [],
    'Промышленность': [
        'Атомная промышленность', 'ВПК', 'Космическая отрасль',
        'Авиастроение', 'Судостроение', 'ТЭК',
        'Добывающая промышленность', 'Иные значимые предприятия',
    ],
    'Транспорт': [
        'Авиатранспорт', 'ЖД транспорт', 'Речной/морской транспорт',
        'Автомобильный транспорт', 'Транспортная инфраструктура',
    ],
    'Национальные интересы России': [
        'Арктика', 'Турция', 'Сирия',
        'Страны СНГ, ЕАЭС', 'Страны БРИКС, АТЭС', 'Иные страны',
    ],
}

SMI_SEPARATE_CATEGORIES = [
    'Материалы в отношении ФСБ', 'Выборы',
    'Вопросы ВПК и космической промышленности',
    'Кадровые распоряжения Правительства РФ', 'Крым',
    'Коррупционные проявления', 'Борьба с терроризмом',
    'Деятельность иностранных спецслужб', 'Социальная напряженность',
    'Законодательная деятельность', 'Информационное противоборство',
    'Компрометирующие материалы', 'Обзор зарубежных СМИ',
    'Санкционная политика стран запада', 'Украина',
    'Иные значимые сообщения',
]

# Переводы рубрик «Экономика» для заголовков отчёта
RUBRIC_TRANSLATIONS_ECONOMY = {
    'Российская экономика': 'Российская экономика',
    'Санкции': 'Санкционная политика',
    'Акции': 'Ситуация на рынке ценных бумаг',
    'Иное': 'Прочие экономические новости',
}

# Переводы рубрик «ЧП» для заголовков отчёта
RUBRIC_TRANSLATIONS_CHP = {
    'Реализации на основе материалов ФСБ': 'Реализации на основе материалов ФСБ',
    'Прочие ЧП': 'Прочие ЧП',
    'Происшествия на авиационном транспорте': 'Происшествия на авиационном транспорте',
    'Прочие криминальные проявления': 'Прочие криминальные проявления',
    'Происшествия на объектах промышленности': 'Происшествия на объектах промышленности',
    'Пожары': 'Пожары',
    'Террористические проявления': 'Террористические проявления',
    'Происшествия на приграничных с Украиной территориях': 'Происшествия на приграничных с Украиной территориях',
    'Происшествия на автомобильном транспорте': 'Происшествия на автомобильном транспорте',
    'Коррупция': 'Коррупция',
    'Происшествия на объектах коммунального хозяйства': 'Происшествия на объектах коммунального хозяйства',
    'Происшествия на железнодорожном транспорте': 'Происшествия на железнодорожном транспорте',
    'Борьба с наркотиками': 'Борьба с наркотиками',
    'Экономические события': 'Экономические события',
    'Экологическая обстановка': 'Экологическая обстановка',
    'Происшествия на водном транспорте': 'Происшествия на водном транспорте',
    'Происшествия, связанные с беспилотными летательными аппаратами': 'Происшествия, связанные с беспилотными летательными аппаратами',
    'Происшествия на объектах транспортной инфраструктуры': 'Происшествия на объектах транспортной инфраструктуры',
    'Паводковая обстановка': 'Паводковая обстановка',
    'Социальная напряженность': 'Социальная напряженность',
    'Эпидемиологическая обстановка': 'Эпидемиологическая обстановка',
    'Резонансные события': 'Резонансные события',
    'Протестное движение': 'Протестное движение',
    'Контрабанда стратегических ресурсов и материалов': 'Контрабанда стратегических ресурсов и материалов',
    'Информационное противоборство': 'Информационное противоборство',
}

MONTH_TRANSLATIONS_GENITIVE = {
    'January': 'Января', 'February': 'Февраля', 'March': 'Марта',
    'April': 'Апреля', 'May': 'Мая', 'June': 'Июня',
    'July': 'Июля', 'August': 'Августа', 'September': 'Сентября',
    'October': 'Октября', 'November': 'Ноября', 'December': 'Декабря',
}


# ─── Кэш загруженных ML-моделей ───────────────────────────────
_model_cache = {}


def load_models(model_dir, rubrics):
    """Загружает pickle-модели из папки. Возвращает dict {rubric: model}.
    Результаты кэшируются по model_dir."""
    if model_dir in _model_cache:
        return _model_cache[model_dir]

    warnings.filterwarnings('ignore')
    models = {}
    for rubric in rubrics:
        model_path = os.path.join(model_dir, f'model-{rubric}.pkl')
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Модель не найдена: {model_path}")
        with open(model_path, 'rb') as f:
            models[rubric] = pickle.load(f)
    _model_cache[model_dir] = models
    return models


# ─── SOURCE_MAPPING ────────────────────────────────────────────
SOURCE_MAPPING = {
    1: 'Znak.com', 2: 'Взгляд',
    3: 'Еженедельник «Военно-промышленный курьер»',
    4: 'Вести - Происшествия', 5: 'Украина.ру',
    9: 'ТАСС - Происшествия', 10: 'Свободная Пресса',
    11: 'Russia Today', 12: 'Росбалт - В России',
    13: 'РИА Новости - Происшествия',
    14: 'Российская Газета - Происшествия',
    15: 'Российская Газета', 16: 'Regnum - Украина',
    17: 'Regnum - Аналитика', 18: 'Regnum - Происшествия',
    19: 'РБК', 20: 'Новая Газета', 21: 'Newsru.com',
    22: 'Мосмонитор', 23: 'Московский Комсомолец',
    25: 'Life.ru - Украина', 26: 'Life.ru', 27: 'Известия',
    28: 'Иносми.ру', 29: 'Инопресса.ру', 30: 'Forbes',
    31: 'Фонтанка.ру - Происшествия', 32: 'Эхо Москвы',
    33: 'Русская служба BBC', 34: 'Аргументы и Факты',
    35: 'EADaily. Все новости', 36: 'ТАСС - Украина',
    37: 'Компромат.ru', 39: 'Комсомольская Правда',
    40: 'Interfax - Происшествия', 41: 'МВД России - ФСБ',
    42: 'Коммерсантъ', 43: 'Коммерсантъ - Регионы',
    44: 'Следственный комитет РФ - ФСБ', 45: 'Версия',
    46: 'Независимая Газета', 47: 'Interfax - Кризис на Украине',
    48: 'Агентство Военных Новостей (Интерфакс)',
    49: 'Росбалт - Статьи', 50: 'Interfax',
    51: 'Первый канал - Новости', 52: 'Распоряжения Правительства',
    53: 'Life.ru - Расследования', 54: 'Newsru.com',
    55: 'Портал ФСБ России',
    56: 'Официальный интернет-портал правовой информации',
    57: 'Росгидромет', 58: 'Фонтанка',
    59: 'ФБУ "Авиалесоохрана"', 61: 'telegram-ВЧКОГПУ',
    62: 'telegram-Baza', 63: 'telegram-Посадки',
    64: 'telegram-МастерПера',
    65: 'Московский Комсомолец Происшествия',
    66: 'Заголовки.ру', 68: 'Lenta.ru',
    69: 'ТАСС - Экономика', 70: 'РИА Новости - Экономика',
    71: 'ВПК.name', 72: 'Финмаркет', 73: 'Рамблер',
    74: 'РИА Новости', 75: 'Gazeta.ru', 76: 'Ведомости',
    77: 'Mail.ru', 78: 'Международная жизнь', 79: 'Regnum',
    80: 'ТАСС', 81: 'НТВ', 82: 'Первый канал', 83: 'Фонтанка',
    84: 'Московский Комсомолец', 85: 'Life.ru', 86: 'Правда.ру',
    87: 'Независимая Газета', 88: 'Свободная Пресса',
    89: 'Царьград', 90: 'Вести.ру', 91: 'РЕН ТВ',
    92: 'Новая Газета',
}

# ─── Примеры для LLM ───────────────────────────────────────────
GOOD_EXAMPLES_ECONOMICS = [
    {"caption": "Центробанк повысил ключевую ставку",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Макроэкономическое решение, влияющее на всю финансовую систему." }'},
    {"caption": "Правительство выделило 50 млрд на АПК",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Крупные государственные расходы в ключевом секторе." }'},
]
BAD_EXAMPLES_ECONOMICS = [
    {"caption": "Акция на гречку в 'Пятерочке'",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Локальная маркетинговая акция ритейлера." }'},
    {"caption": "Советы финансового блогера",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Общие советы, а не новость." }'},
]


# ─── Утилиты БД ────────────────────────────────────────────────
def get_db():
    """Создаёт и возвращает соединение с PostgreSQL."""
    return psycopg2.connect(**DB_CONFIG)


def fetch_news(start_dt: str, end_dt: str, source_ids=None):
    """Загружает новости из БД за период. Возвращает список словарей."""
    conn = get_db()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        query = """
            SELECT "Text" as text, "LoadDate" as load_date,
                   "PDate" as pub_date, "caption", "sourceid" as source_id
            FROM "texts"
            WHERE "PDate" >= %s AND "PDate" <= %s
        """
        params = [start_dt, end_dt]

        if source_ids:
            placeholders = ','.join(['%s'] * len(source_ids))
            query += f' AND "sourceid" IN ({placeholders})'
            params.extend(source_ids)

        query += ' ORDER BY "PDate" DESC'
        cur.execute(query, params)
        rows = cur.fetchall()

        for row in rows:
            row['source_name'] = SOURCE_MAPPING.get(row['source_id'], str(row['source_id']))
            if row['load_date']:
                row['load_date'] = row['load_date'].strftime("%d.%m.%Y %H:%M")
            if row['pub_date']:
                row['pub_date'] = row['pub_date'].strftime("%d.%m.%Y %H:%M")
            # Обрезаем текст для списка (полный текст доступен по клику)
            row['text_preview'] = (row['text'][:300] + '…') if row['text'] and len(row['text']) > 300 else row['text']
        return rows
    finally:
        conn.close()


# ─── Этап 1: Первичная ML-классификация ────────────────────────
def classify_news_stage1(news_items, report_type, threshold=0.5):
    """
    Первичная бинарная классификация: отсеивает неважные новости с помощью
    обученных sklearn-моделей (как classify_economic_news / classify_chp_news /
    classify_media_review в uishka.py).

    news_items: список словарей с ключами text, caption, source_name, pub_date, load_date
    report_type: 'Экономика' | 'Обзор СМИ' | 'ЧП'
    threshold: порог вероятности (0.0–1.0)

    Возвращает список прошедших фильтр словарей с добавленным ключом 'probability'.
    """
    if report_type == 'Экономика':
        model_dir = MODEL_PATHS['models']
        rubrics = ['Мимо', 'Экономика']
        target_rubric = 'Экономика'
    elif report_type == 'Обзор СМИ':
        model_dir = MODEL_PATHS['modelsSMI']
        rubrics = ['Мимо', 'Обзор СМИ']
        target_rubric = 'Обзор СМИ'
    elif report_type == 'ЧП':
        model_dir = MODEL_PATHS['modelsCHP']
        rubrics = ['Мимо', 'ЧП']
        target_rubric = 'ЧП'
    else:
        raise ValueError(f"Неизвестный тип классификации: {report_type}")

    models = load_models(model_dir, rubrics)
    result = []

    for item in news_items:
        text = item.get('text', '') or ''
        predicted_probabilities = {}
        for rubric, model in models.items():
            probability = model.predict_proba([text])[0][1]
            predicted_probabilities[rubric] = probability

        max_probability = max(predicted_probabilities.values())
        predicted_category = max(predicted_probabilities, key=predicted_probabilities.get)

        if predicted_category == target_rubric and max_probability >= threshold:
            enriched = dict(item)
            enriched['probability'] = round(max_probability, 4)
            result.append(enriched)

    return result


# ─── Этап 2: Категоризация по рубрикам (для отчёта) ────────────
def classify_news_for_report(news_items, report_type):
    """
    Вторичная классификация: распределяет новости по подрубрикам
    (как classify_news_for_report в uishka.py).

    Возвращает dict {рубрика: [(title, text, source, pdate), ...]}
    """
    if 'Экономическ' in report_type or report_type == 'Экономика':
        model_dir = MODEL_PATHS['models_clf2']
        rubrics = RUBRICS_ECONOMY
    elif 'Обзор' in report_type or report_type == 'Обзор СМИ':
        model_dir = MODEL_PATHS['modelsSMI_clf2']
        rubrics = RUBRICS_SMI
    elif 'ЧП' in report_type:
        model_dir = MODEL_PATHS['modelsCHP_clf2']
        rubrics = RUBRICS_CHP
    else:
        raise ValueError(f"Неизвестный тип отчёта: {report_type}")

    models = load_models(model_dir, rubrics)
    classified_news = {rubric: [] for rubric in rubrics}

    for item in news_items:
        text = item.get('text', '') or ''
        title = item.get('caption', '') or ''
        source = item.get('source_name', '') or ''
        pdate = item.get('pub_date', '') or ''

        try:
            predicted_probabilities = {}
            for rubric, model in models.items():
                probability = model.predict_proba([text])[0][1]
                predicted_probabilities[rubric] = probability
            predicted_category = max(predicted_probabilities, key=predicted_probabilities.get)

            if predicted_category in classified_news:
                classified_news[predicted_category].append((title, text, source, pdate))
        except Exception as e:
            print(f"Ошибка при классификации новости '{title}': {e}")
            traceback.print_exc()

    return classified_news


# ─── LLM-фильтр (вторая ступень, опциональная) ────────────────
def classify_with_llm(news_list, report_type, good_examples, bad_examples):
    """Отправляет пачку новостей к LLM для дополнительной фильтрации."""
    prompt_text = (
        f"ТЫ — опытный аналитик, готовящий сводку '{report_type}'. "
        "Проанализируй список новостей и для КАЖДОЙ прими решение: важна она для федеральной повестки или нет. "
        "Верни ответ СТРОГО в виде JSON-массива. "
        "Каждый объект: 'id', 'decision' ('ДА'/'НЕТ'), краткое 'reasoning'.\n\n"
        "### ПРИМЕРЫ:\n"
    )
    for ex in good_examples:
        r = json.loads(ex['json_reasoning'])['reasoning']
        prompt_text += f"- '{ex['caption']}' -> ВАЖНА. {r}\n"
    for ex in bad_examples:
        r = json.loads(ex['json_reasoning'])['reasoning']
        prompt_text += f"- '{ex['caption']}' -> НЕВАЖНА. {r}\n"

    prompt_text += "\n### ПРОАНАЛИЗИРУЙ:\n"
    prompt_text += json.dumps(news_list, ensure_ascii=False)
    prompt_text += "\n\nОТВЕТ (ТОЛЬКО JSON-МАССИВ):"

    grammar = r'''
    root   ::= "[" ws ( object ("," ws object)* )? ws "]"
    object ::= "{" ws "\"id\"" ws ":" ws number "," ws "\"decision\"" ws ":" ws decision "," ws "\"reasoning\"" ws ":" ws string "}"
    string ::= "\"" ( [^"\\] | "\\" . )* "\""
    number ::= [0-9]+
    decision ::= "\"ДА\"" | "\"НЕТ\""
    ws ::= [ \t\n]*
    '''

    data = {
        "messages": [{"role": "user", "content": prompt_text}],
        "temperature": 0.1,
        "max_tokens": 2048,
        "grammar": grammar,
    }
    try:
        resp = http_requests.post(LLM_URL, json=data, timeout=600)
        resp.raise_for_status()
        return json.loads(resp.json()['choices'][0]['message']['content'])
    except Exception as e:
        print(f"LLM error: {e}")
        traceback.print_exc()
        return None  # None = LLM недоступен (а не пустой список)


# ─── Word-экспорт (полный, как в uishka.py) ───────────────────
def _clean_news_text(text):
    """Очистка текста новости от мусора (скобки, ссылки)."""
    text = re.sub(r'\[.{0,10}\]', '', text)
    text = re.sub(r'Ссылки:.*$', '', text, flags=re.DOTALL)
    text = re.sub(r'Изображения:.*$', '', text, flags=re.DOTALL)
    return text.strip()


def _split_to_paragraphs(text):
    """Разбивает текст на параграфы — по \\r, \\n, или группирует по 3 предложения."""
    paragraphs = re.split(r'\r|\n|\\\\', text)
    if len(paragraphs) == 1:
        sentences = re.split(r'(?<=[.!?])\s+', text)
        paragraphs = [' '.join(sentences[i:i + 3]) for i in range(0, len(sentences), 3)]
    return [p.strip() for p in paragraphs if p.strip()]


def _format_date(pdate_str):
    """Пытается парсить дату и привести к формату ДД-ММ-ГГГГ ЧЧ:ММ:СС."""
    for fmt in ('%Y-%d-%m %H:%M:%S', '%d.%m.%Y %H:%M', '%Y-%m-%d %H:%M:%S', '%d.%m.%Y %H:%M:%S'):
        try:
            date_object = datetime.strptime(pdate_str, fmt)
            return date_object.strftime('%d-%m-%Y %H:%M:%S')
        except (ValueError, TypeError):
            continue
    return pdate_str  # если не удалось — вернуть как есть


def _add_doc_header(doc, report_type, report_time=None):
    """Добавляет шапку документа (таблица с логотипом и заголовком), как add_header в uishka.py."""
    from docx import Document
    from docx.shared import Pt, Inches
    from docx.oxml.ns import nsdecls
    from docx.oxml import parse_xml

    table = doc.add_table(rows=1, cols=2)
    table.style = 'Table Grid'

    # Убираем границы, ставим серый фон
    for row in table.rows:
        for cell in row.cells:
            cell._element.get_or_add_tcPr().append(
                parse_xml(
                    r'<w:tcBorders %s><w:top w:val="nil"/><w:left w:val="nil"/>'
                    r'<w:bottom w:val="nil"/><w:right w:val="nil"/></w:tcBorders>' % nsdecls('w'))
            )
            cell._element.get_or_add_tcPr().append(
                parse_xml(r'<w:shd %s w:fill="#F2F2F2"/>' % nsdecls('w'))
            )

    cell_with_image = table.cell(0, 0)
    cell_with_text = table.cell(0, 1)
    cell_with_image.width = Inches(1)
    cell_with_text.width = Inches(8)

    # Логотип (если есть файл 123.png рядом с uishka.py)
    logo_path = os.path.join(BASE_DIR, '123.png')
    if os.path.exists(logo_path):
        paragraph = cell_with_image.paragraphs[0]
        run = paragraph.add_run()
        run.add_picture(logo_path, width=Inches(1.00), height=Inches(1.40))

    # Текст шапки
    paragraph = cell_with_text.paragraphs[0]
    paragraph.alignment = 1  # По центру

    current_date = datetime.now()
    month_str_en = current_date.strftime("%B").capitalize()
    month_str = MONTH_TRANSLATIONS_GENITIVE.get(month_str_en, month_str_en)

    if 'Экономическ' in report_type or report_type == 'Экономика':
        _add_header_runs(paragraph, [
            ("Газета\n", 14), ("Группа журналистики\n", 14),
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
            ("Газета\n", 14), ("Группа журналистики\n", 14),
            ("Обзор сетевых СМИ\n", 16),
            (f"{current_date.day} {month_str} {current_date.year} года\n", 16),
            (f"по состоянию на {current_date.strftime('%H:%M')}\n", 16),
        ])
    elif 'ЧП' in report_type:
        _add_header_runs(paragraph, [
            ("Газета\n", 12), ("Группа журналистики\n", 12),
            ("Сведения о происшествиях в России\n", 16),
            ("по информации в СМИ\n", 16),
            (f"{current_date.day} {month_str} {current_date.year} года\n", 12),
        ])


def _add_header_runs(paragraph, items):
    """Добавляет серию жирных run с шрифтом Tahoma."""
    from docx.shared import Pt
    for text, size in items:
        run = paragraph.add_run(text)
        run.bold = True
        run.font.name = 'Tahoma'
        run.font.size = Pt(size)


def _add_toc(doc):
    """Добавляет поле автоматического содержания (TOC) в документ."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    toc_paragraph = doc.add_paragraph()
    run = toc_paragraph.add_run()
    fldChar = OxmlElement('w:fldChar')
    fldChar.set(qn('w:fldCharType'), 'begin')
    instrText = OxmlElement('w:instrText')
    instrText.set(qn('xml:space'), 'preserve')
    instrText.text = 'TOC \\o "1-3" \\h \\z \\u'
    run._r.append(fldChar)
    run._r.append(instrText)

    fldCharSeparate = OxmlElement('w:fldChar')
    fldCharSeparate.set(qn('w:fldCharType'), 'separate')
    fldCharEnd = OxmlElement('w:fldChar')
    fldCharEnd.set(qn('w:fldCharType'), 'end')
    run._r.append(fldCharSeparate)
    run._r.append(fldCharEnd)


def _add_page_number(doc):
    """Добавляет номера страниц в колонтитул (как add_page_number в uishka.py)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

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
    """Применяет стили к документу (Heading 1, Heading 2, Normal — как в uishka.py)."""
    from docx.shared import Pt, Inches, RGBColor

    for paragraph in doc.paragraphs:
        if paragraph.style.name == 'Heading 1':
            for run in paragraph.runs:
                run.font.name = 'Times New Roman'
            paragraph.style.font.name = 'Times New Roman'
            paragraph.style.font.size = Pt(17)
            paragraph.paragraph_format.first_line_indent = Inches(0.39)
            paragraph.paragraph_format.alignment = 3  # По ширине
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


def _add_news_to_doc(doc, title, text, source, pdate):
    """Добавляет одну новость в документ (заголовок + параграфы текста)."""
    from docx.shared import Inches

    text = _clean_news_text(text)
    date_str = _format_date(pdate)

    news_heading = doc.add_heading(title + f" ({source}, {date_str})", level=2)
    news_heading.style.font.name = 'Times New Roman'

    paragraphs = _split_to_paragraphs(text)
    for para in paragraphs:
        news_paragraph = doc.add_paragraph(para)
        news_paragraph.paragraph_format.first_line_indent = Inches(0.39)
        news_paragraph.style.font.name = 'Times New Roman'
    doc.add_paragraph()


def generate_report_docx(classified_news, report_type):
    """
    Генерирует полноценный .docx отчёт с рубриками, содержанием и стилями —
    точь-в-точь как create_report в uishka.py. Возвращает BytesIO.
    """
    from docx import Document
    from docx.shared import Pt, Cm, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.5)

    # Извлекаем время из названия отчёта (e.g. "09-00 - Экономическая обстановка")
    report_time = None
    match = re.search(r"(\d{2}-\d{2})", report_type)
    if match:
        report_time = match.group(1).replace("-", ":")

    _add_doc_header(doc, report_type, report_time)
    _add_toc(doc)
    doc.add_page_break()

    # ─── Наполняем рубриками ───────────────────────────────────
    if 'Экономическ' in report_type or report_type == 'Экономика':
        for category in RUBRIC_TRANSLATIONS_ECONOMY:
            if category in classified_news and classified_news[category]:
                translated = RUBRIC_TRANSLATIONS_ECONOMY[category]
                category_heading = doc.add_heading(translated, level=1)
                category_heading.style.font.name = 'Times New Roman'
                for title, text, source, pdate in classified_news[category]:
                    _add_news_to_doc(doc, title, text, source, pdate)

    elif 'Обзор' in report_type or report_type == 'Обзор СМИ':
        # Сгруппированные категории
        for group, categories in SMI_GROUPS.items():
            group_news = []
            for cat in categories:
                if cat in classified_news and classified_news[cat]:
                    group_news.extend(classified_news[cat])
            if group_news:
                group_heading = doc.add_heading(group, level=1)
                group_heading.style.font.name = 'Times New Roman'
                for cat in categories:
                    if cat in classified_news and classified_news[cat]:
                        cat_heading = doc.add_heading(cat, level=1)
                        cat_heading.style.font.name = 'Times New Roman'
                        for title, text, source, pdate in classified_news[cat]:
                            _add_news_to_doc(doc, title, text, source, pdate)

        # Отдельные категории
        for cat in SMI_SEPARATE_CATEGORIES:
            if cat in classified_news and classified_news[cat]:
                cat_heading = doc.add_heading(cat, level=1)
                cat_heading.style.font.name = 'Times New Roman'
                for title, text, source, pdate in classified_news[cat]:
                    _add_news_to_doc(doc, title, text, source, pdate)

    elif 'ЧП' in report_type:
        for category, news_items_list in classified_news.items():
            if news_items_list:
                translated = RUBRIC_TRANSLATIONS_CHP.get(category, category)
                category_heading = doc.add_heading(translated, level=1)
                category_heading.style.font.name = 'Times New Roman'
                for title, text, source, pdate in news_items_list:
                    _add_news_to_doc(doc, title, text, source, pdate)

    # ─── Финализация ───────────────────────────────────────────
    _apply_doc_styles(doc)

    p_end = doc.add_paragraph()
    p_end.add_run('Орфография и стилистика оригиналов сохранены').italic = True
    p_end.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    _add_page_number(doc)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def generate_simple_docx(news_items, report_type):
    """Простой экспорт (без рубрикации) — для случая когда модели _clf2 недоступны."""
    from docx import Document
    from docx.shared import Pt, Cm, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(1.9)
        section.right_margin = Cm(1.5)

    _add_doc_header(doc, report_type)
    doc.add_page_break()

    for item in news_items:
        title = item.get('caption', '')
        text = item.get('text', '') or ''
        source = item.get('source_name', '')
        pdate = item.get('pub_date', '')
        _add_news_to_doc(doc, title, text, source, pdate)

    _apply_doc_styles(doc)

    p_end = doc.add_paragraph()
    p_end.add_run('Орфография и стилистика оригиналов сохранены').italic = True
    p_end.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    _add_page_number(doc)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


# ─── Сохранение отчёта на сетевой диск (как в uishka.py) ───────
MONTH_TRANSLATIONS_NOMINATIVE = {
    'January': 'Январь', 'February': 'Февраль', 'March': 'Март',
    'April': 'Апрель', 'May': 'Май', 'June': 'Июнь',
    'July': 'Июль', 'August': 'Август', 'September': 'Сентябрь',
    'October': 'Октябрь', 'November': 'Ноябрь', 'December': 'Декабрь',
}


def _save_to_network_share(doc, report_type):
    r"""
    Сохраняет отчёт на сетевой диск (как в uishka.py).
    Путь: \\192.168.10.252\Public\!СВОДКИ\CC\{год}\{ММ - Месяц}\{дд.мм.гггг}\{имя}.docx
    Возвращает путь сохранения или None при ошибке.
    """
    try:
        current_date = datetime.now()
        date_str = current_date.strftime('%d.%m.%Y')
        month_num = current_date.strftime('%m')
        month_str_en = current_date.strftime('%B').capitalize()
        year_str = current_date.strftime('%Y')

        month_name = MONTH_TRANSLATIONS_NOMINATIVE.get(month_str_en, month_str_en)
        month_folder = f"{month_num} - {month_name}"

        # Имя файла зависит от типа отчёта (как в оригинале)
        if 'Обзор' in report_type:
            file_name = f"{report_type}.docx"
        else:
            file_name = f"{current_date.strftime('%d%m')} - {report_type}.docx"

        save_directory = os.path.join(NETWORK_SHARE_BASE, year_str, month_folder, date_str)

        # Монтируем сетевой путь (Windows: net use)
        try:
            subprocess.run(
                ['net', 'use', NETWORK_SHARE_BASE, NETWORK_SHARE_PASS,
                 f'/USER:{NETWORK_SHARE_USER}', '/persistent:no'],
                check=True, capture_output=True, timeout=10
            )
        except Exception as e:
            print(f"Предупреждение: не удалось смонтировать сетевой путь: {e}")
            # Продолжаем — возможно, уже смонтирован

        os.makedirs(save_directory, exist_ok=True)
        save_path = os.path.join(save_directory, file_name)
        doc.save(save_path)
        print(f"Отчёт сохранён на сетевой диск: {save_path}")
        return save_path
    except Exception as e:
        print(f"Ошибка сохранения на сетевой диск: {e}")
        traceback.print_exc()
        return None


# ─── Хранилище сессий (in-memory, для отчётов/фильтров) ────────
# В продакшене — Redis / БД
reports_store = {}     # {report_name: [news_items]}
filters_store = {}     # {filter_name: [source_ids]}


# ─── Маршруты ──────────────────────────────────────────────────
@app.route('/')
def index():
    """Главная страница — лента новостей."""
    return render_template('index.html',
                           sources=SOURCE_MAPPING,
                           reports=list(reports_store.keys()),
                           filters=filters_store)


@app.route('/api/news')
def api_news():
    """API: получить новости за период."""
    start = request.args.get('start', '')
    end = request.args.get('end', '')
    source_filter = request.args.getlist('sources[]', type=int)
    search = request.args.get('search', '').strip().lower()

    if not start or not end:
        return jsonify({"error": "Укажите start и end"}), 400

    try:
        news = fetch_news(start, end, source_filter or None)
    except Exception as e:
        return jsonify({"error": f"Ошибка БД: {str(e)}"}), 500

    # Фильтр по поиску
    if search:
        news = [n for n in news
                if search in (n.get('caption') or '').lower()
                or search in (n.get('text') or '').lower()]

    return jsonify({"news": news, "count": len(news)})


@app.route('/api/news/<int:index>')
def api_news_detail(index):
    """API: получить полный текст одной новости (по индексу из сессии)."""
    news = session.get('last_news', [])
    if 0 <= index < len(news):
        return jsonify(news[index])
    return jsonify({"error": "Новость не найдена"}), 404


@app.route('/api/classify', methods=['POST'])
def api_classify():
    """
    API: двухэтапная классификация (как в uishka.py).
    Этап 1: ML-модели (pickle) фильтруют новости по типу.
    Этап 2 (опциональный): LLM-фильтр для дополнительной проверки.

    Запрос: { news: [...], report_type: 'Экономика'|'Обзор СМИ'|'ЧП',
              threshold: 50, use_llm: true/false }
    """
    data = request.json
    news_items = data.get('news', [])
    report_type = data.get('report_type', 'Экономика')
    threshold = data.get('threshold', 50) / 100.0  # Из процентов в дробь
    use_llm = data.get('use_llm', False)

    if not news_items:
        return jsonify({"error": "Нет новостей для классификации"}), 400

    # ─── Этап 1: Локальные ML-модели ───────────────────────────
    try:
        stage1_results = classify_news_stage1(news_items, report_type, threshold)
    except FileNotFoundError as e:
        # Модели не найдены — сообщаем, но не падаем
        print(f"ML-модели не найдены: {e}")
        return jsonify({
            "error": f"ML-модели не найдены: {e}. "
                     f"Убедитесь, что папки models/, modelsCHP/, modelsSMI/ находятся рядом с папкой web/.",
            "results": [],
            "stage1_count": 0,
        }), 500
    except Exception as e:
        print(f"Ошибка ML-классификации: {e}")
        traceback.print_exc()
        return jsonify({"error": f"Ошибка ML-классификации: {str(e)}"}), 500

    # ─── Этап 2 (опциональный): LLM-фильтр ───────────────────
    llm_results = None
    llm_error = None
    final_news = stage1_results

    if use_llm and stage1_results:
        # Отправляем пачками по 3 (как batch_size=3 в uishka.py)
        batch_size = 3
        all_llm_results = []
        llm_failed = False

        for i in range(0, len(stage1_results), batch_size):
            batch = stage1_results[i:i + batch_size]
            batch_for_llm = [{"id": j, "caption": item.get('caption', '')}
                             for j, item in enumerate(batch, start=i)]

            results_from_batch = classify_with_llm(
                batch_for_llm, report_type,
                GOOD_EXAMPLES_ECONOMICS, BAD_EXAMPLES_ECONOMICS
            )

            if results_from_batch is None:
                # LLM недоступен — используем только ML-результаты
                llm_failed = True
                llm_error = "LLM-сервер недоступен. Показаны результаты только ML-классификации."
                break
            all_llm_results.extend(results_from_batch)

        if not llm_failed and all_llm_results:
            approved_ids = {res['id'] for res in all_llm_results if res.get('decision') == 'ДА'}
            final_news = [item for i, item in enumerate(stage1_results) if i in approved_ids]
            llm_results = all_llm_results

    # Формируем ответ
    response = {
        "results": [
            {
                "id": i,
                "caption": item.get('caption', ''),
                "source_name": item.get('source_name', ''),
                "pub_date": item.get('pub_date', ''),
                "probability": item.get('probability', 0),
                "decision": "ДА",
                "reasoning": f"ML-модель: вероятность {item.get('probability', 0):.1%}",
            }
            for i, item in enumerate(final_news)
        ],
        "classified_news": final_news,
        "stage1_count": len(stage1_results),
        "final_count": len(final_news),
    }

    if llm_results:
        response["llm_results"] = llm_results
    if llm_error:
        response["llm_warning"] = llm_error

    return jsonify(response)


@app.route('/api/reports', methods=['GET'])
def api_reports_list():
    """API: список отчётов."""
    return jsonify({"reports": list(reports_store.keys())})


@app.route('/api/reports', methods=['POST'])
def api_reports_create():
    """API: создать отчёт."""
    data = request.json
    name = data.get('name', '').strip()
    if not name:
        return jsonify({"error": "Укажите название отчёта"}), 400
    reports_store[name] = data.get('news', [])
    return jsonify({"ok": True, "name": name})


@app.route('/api/reports/<name>', methods=['GET'])
def api_report_get(name):
    """API: получить содержимое отчёта."""
    if name not in reports_store:
        return jsonify({"error": "Отчёт не найден"}), 404
    return jsonify({"name": name, "news": reports_store[name]})


@app.route('/api/reports/<name>', methods=['DELETE'])
def api_report_delete(name):
    """API: удалить отчёт."""
    reports_store.pop(name, None)
    return jsonify({"ok": True})


@app.route('/api/reports/<name>/add', methods=['POST'])
def api_report_add_news(name):
    """API: добавить новости в отчёт."""
    if name not in reports_store:
        return jsonify({"error": "Отчёт не найден"}), 404
    data = request.json
    news = data.get('news', [])
    reports_store[name].extend(news)
    return jsonify({"ok": True, "count": len(reports_store[name])})


@app.route('/api/classify_for_report', methods=['POST'])
def api_classify_for_report():
    """
    API: рубрикация новостей для отчёта (этап 2 classify_news_for_report).
    Возвращает classified_news как JSON для редактирования пользователем
    (аналог edit_classified_news в uishka.py).
    """
    data = request.json
    news_items = data.get('news', [])
    report_type = data.get('report_type', 'Экономика')

    if not news_items:
        return jsonify({"error": "Нет новостей для рубрикации"}), 400

    try:
        classified = classify_news_for_report(news_items, report_type)
        # Конвертируем в JSON-формат: {rubric: [{title, text, source, pdate}, ...]}
        result = {}
        for rubric, items in classified.items():
            result[rubric] = [
                {"title": t, "text": tx, "source": s, "pdate": p}
                for t, tx, s, p in items
            ]
        return jsonify({"classified_news": result, "rubrics": list(classified.keys())})
    except FileNotFoundError as e:
        return jsonify({"error": f"Модели не найдены: {e}"}), 500
    except Exception as e:
        print(f"Ошибка рубрикации: {e}")
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route('/api/export', methods=['POST'])
def api_export_docx():
    """
    API: экспортировать отчёт в .docx (как в uishka.py).
    Принимает classified_news (отредактированный пользователем) или news (сырые).
    Сохраняет на сетевой диск.
    """
    data = request.json
    report_type = data.get('report_type', 'Сводка')
    classified_news_raw = data.get('classified_news')  # Отредактированный результат
    news_items = data.get('news', [])

    if not classified_news_raw and not news_items:
        return jsonify({"error": "Нет новостей для экспорта"}), 400

    save_path = None

    try:
        if classified_news_raw:
            # Пользователь отредактировал рубрики — используем как есть
            classified_news = {}
            for rubric, items in classified_news_raw.items():
                classified_news[rubric] = [
                    (item['title'], item['text'], item['source'], item['pdate'])
                    for item in items
                ]
            buf = generate_report_docx(classified_news, report_type)

            # Сохраняем на сетевой диск
            try:
                from docx import Document as DocxDocument
                buf_copy = BytesIO(buf.getvalue())
                doc_for_save = DocxDocument(buf_copy)
                save_path = _save_to_network_share(doc_for_save, report_type)
            except Exception as e:
                print(f"Не удалось сохранить на сетевой диск: {e}")
        else:
            # Нет отредактированных рубрик — классифицируем автоматически
            try:
                classified_news = classify_news_for_report(news_items, report_type)
                buf = generate_report_docx(classified_news, report_type)
            except FileNotFoundError as e:
                print(f"Модели _clf2 не найдены ({e}), используем простой экспорт")
                buf = generate_simple_docx(news_items, report_type)
            except Exception as e:
                print(f"Ошибка генерации отчёта: {e}")
                traceback.print_exc()
                buf = generate_simple_docx(news_items, report_type)

            # Сохраняем на сетевой диск
            try:
                from docx import Document as DocxDocument
                buf_copy = BytesIO(buf.getvalue())
                doc_for_save = DocxDocument(buf_copy)
                save_path = _save_to_network_share(doc_for_save, report_type)
            except Exception as e:
                print(f"Не удалось сохранить на сетевой диск: {e}")
    except Exception as e:
        print(f"Ошибка экспорта: {e}")
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

    if save_path:
        return jsonify({"ok": True, "save_path": save_path})
    else:
        return jsonify({"ok": True, "save_path": None,
                        "warning": "Отчёт сгенерирован, но не удалось сохранить на сетевой диск"})


@app.route('/api/filters', methods=['GET'])
def api_filters_list():
    """API: список фильтров."""
    return jsonify({"filters": filters_store})


@app.route('/api/filters', methods=['POST'])
def api_filters_create():
    """API: создать фильтр."""
    data = request.json
    name = data.get('name', '').strip()
    sources = data.get('sources', [])
    if not name:
        return jsonify({"error": "Укажите название"}), 400
    filters_store[name] = sources
    return jsonify({"ok": True})


@app.route('/api/filters/<name>', methods=['DELETE'])
def api_filters_delete(name):
    """API: удалить фильтр."""
    filters_store.pop(name, None)
    return jsonify({"ok": True})


# ─── Запуск ─────────────────────────────────────────────────────
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)
