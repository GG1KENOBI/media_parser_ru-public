"""
Конфигурация приложения GeNA Web.
Все настройки, константы, маппинги источников, рубрик и т.д.
"""

import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Загружаем .env из корня проекта (секреты не должны лежать в коде)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, '.env'))
except ImportError:
    pass


def _require_env(name, hint=''):
    """Читает обязательную переменную окружения или падает с понятным сообщением."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"Не задана переменная окружения {name}. "
            f"Скопируйте .env.example в .env и заполните значения. {hint}".strip()
        )
    return value


def _env_flag(name, default=False):
    """Булева переменная окружения: 1/true/yes/on."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


# ─── Flask ──────────────────────────────────────────────────────
SECRET_KEY = _require_env("SECRET_KEY")
FLASK_DEBUG = _env_flag("FLASK_DEBUG", False)
SESSION_COOKIE_SECURE = _env_flag("SESSION_COOKIE_SECURE", False)

# ─── PostgreSQL (новостная БД) ──────────────────────────────────
DB_CONFIG = {
    "host": os.environ.get("GENA_DB_HOST", "192.168.10.125"),
    "database": os.environ.get("GENA_DB_NAME", "GENA_DB"),
    "user": os.environ.get("GENA_DB_USER", "admin1"),
    "password": _require_env("GENA_DB_PASS", "Пароль PostgreSQL."),
    "port": int(os.environ.get("GENA_DB_PORT", 5432)),
}

# ─── Состояние приложения (SQLite локально / PostgreSQL в production) ───
# GENA_STATE_DB=postgresql+psycopg2://user:pass@host:5432/GENA_DB
# Если не задан — используется локальный SQLite.
SQLALCHEMY_DATABASE_URI = (
    os.environ.get("GENA_STATE_DB")
    or os.environ.get("GENA_LOCAL_DB")
    or "sqlite:///" + os.path.join(BASE_DIR, "web", "gena.db")
)
STATE_DB_KIND = "postgresql" if SQLALCHEMY_DATABASE_URI.startswith("postgres") else "sqlite"

# ─── Очередь задач (Redis + RQ) ───────────────────────────────
# Пусто — локальный in-memory fallback. В production: redis://redis:6379/0
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
QUEUE_NAME = os.environ.get("QUEUE_NAME", "gena")
# Сводки и ручные отчёты идут в отдельную очередь, чтобы не ждать парсеры.
PRIORITY_QUEUE_NAME = os.environ.get(
    "PRIORITY_QUEUE_NAME", f"{QUEUE_NAME}:priority"
)
TASK_TTL_SECONDS = int(os.environ.get("TASK_TTL_SECONDS", "86400"))
RQ_JOB_TIMEOUT = int(os.environ.get("RQ_JOB_TIMEOUT", "7200"))
USE_REDIS_TASKS = bool(REDIS_URL)

# ─── Парсеры новостей (ParserbI) ──────────────────────────────
PARSERS_DIR = os.environ.get(
    "PARSERS_DIR", os.path.join(BASE_DIR, "..", "ParserbI")
)
PARSER_TIMEOUT_SECONDS = int(os.environ.get("PARSER_TIMEOUT_SECONDS", "600"))
PARSER_GRACE_MINUTES = int(os.environ.get("PARSER_GRACE_MINUTES", "60"))
PARSER_BATCH = int(os.environ.get("PARSER_BATCH", "5"))

# ─── Сбор постов Telegram ─────────────────────────────────────
# rsshub — публичные зеркала (без VPS/ключей); relay — свой VPS;
# proxy — t.me через прокси; direct — t.me напрямую.
TG_TRANSPORT = os.environ.get("TG_TRANSPORT", "rsshub")
TG_RSSHUB_URLS = [
    u.strip() for u in os.environ.get(
        "TG_RSSHUB_URLS",
        "https://rsshub.rssforever.com,https://hub.slarker.me",
    ).split(",") if u.strip()
]
TG_RELAY_URL = os.environ.get("TG_RELAY_URL", "").strip()
TG_RELAY_TOKEN = os.environ.get("TG_RELAY_TOKEN", "").strip()
TG_HTTP_PROXY = os.environ.get("TG_HTTP_PROXY", "").strip()
TG_POSTS_BATCH = int(os.environ.get("TG_POSTS_BATCH", "50"))
TG_POSTS_INTERVAL_MIN = int(os.environ.get("TG_POSTS_INTERVAL_MIN", "15"))

# ─── Доставка сводок: почта и синхронизация ────────────────────
DELIVERY_SOURCE = os.environ.get(
    'DELIVERY_SOURCE', r'\\192.168.10.252\Public\!СВОДКИ\CC'
)
DELIVERY_SYNC_DEST = os.environ.get(
    'DELIVERY_SYNC_DEST', r'\\192.168.11.250\Svodka_3A'
)
# Отдельные SMB-учётки для приёмника (если отличаются от REPORT_SHARE_*).
DELIVERY_SYNC_USER = os.environ.get('DELIVERY_SYNC_USER', '').strip()
DELIVERY_SYNC_PASS = os.environ.get('DELIVERY_SYNC_PASS', '').strip()
DELIVERY_LEGACY_STATE = os.environ.get(
    'DELIVERY_LEGACY_STATE',
    r'C:\Users\user\Desktop\structured_project\runtime\send_state.json',
)
EMAIL_REPORT_KEYWORD = os.environ.get('EMAIL_REPORT_KEYWORD', 'Обзор СМИ')
EMAIL_SUBJECT = os.environ.get('EMAIL_SUBJECT', 'Сводка.')
EMAIL_BODY = os.environ.get('EMAIL_BODY', 'Новостная сводка.')
EMAIL_WINDOW_START = os.environ.get('EMAIL_WINDOW_START', '19:00')
EMAIL_WINDOW_END = os.environ.get('EMAIL_WINDOW_END', '00:30')
EMAIL_CHECK_INTERVAL_MIN = int(os.environ.get('EMAIL_CHECK_INTERVAL_MIN', '5'))
EMAIL_MIN_FILE_AGE_SEC = int(os.environ.get('EMAIL_MIN_FILE_AGE_SEC', '90'))
EMAIL_CROP_PARAGRAPHS = int(os.environ.get('EMAIL_CROP_PARAGRAPHS', '3'))
SMTP_HOST = os.environ.get('SMTP_HOST', 'smtp.rambler.ru')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '465'))
SMTP_USER = os.environ.get('SMTP_USER', '').strip()
SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')
SMTP_FROM = os.environ.get('SMTP_FROM', 'News bot <senderhuman@ro.ru>')
MAIL_TO = [x.strip() for x in os.environ.get('MAIL_TO', '').split(',') if x.strip()]
SYNC_UPDATE_WORD = _env_flag('SYNC_UPDATE_WORD', True)
SYNC_GRACE_MINUTES = int(os.environ.get('SYNC_GRACE_MINUTES', '120'))
DELIVERY_SCHEDULER = _env_flag('DELIVERY_SCHEDULER', True)

# ─── Выгрузка UIML в Spider (192.168.11.250) ───────────────────
SPIDER_SHARE = os.environ.get('SPIDER_SHARE', r'\\192.168.11.250\Spider')
UIML_EXPORT_DIR = os.environ.get(
    'UIML_EXPORT_DIR', os.path.join(BASE_DIR, 'runtime', 'uiml_export')
)
UIML_EXPORT_WINDOW_HOURS = int(os.environ.get('UIML_EXPORT_WINDOW_HOURS', '24'))
UIML_EXPORT_QUIET_MINUTES = int(os.environ.get('UIML_EXPORT_QUIET_MINUTES', '15'))
UIML_EXPORT_MAX_NEWS = int(os.environ.get('UIML_EXPORT_MAX_NEWS', '2000'))
UIML_EXPORT_KEEP_DAYS = int(os.environ.get('UIML_EXPORT_KEEP_DAYS', '30'))
UIML_AUTO = _env_flag('UIML_AUTO', True)
# real — в <Source> пишем реальный источник (иначе Spider схлопывает все
# новости в один source и показывает его имя, например Mail.ru).
# gena — старое поведение с фиксированным кодом "gena".
UIML_SOURCE_MODE = os.environ.get('UIML_SOURCE_MODE', 'real').strip().lower()

# Перед сборкой фокус-сводки обновлять именно её Telegram-каналы.
FOCUS_PRESYNC = _env_flag('FOCUS_PRESYNC', True)

# ─── Детектор AI-текста (русский, ONNX CPU) ────────────────────
AI_DETECTOR_ENABLED = _env_flag('AI_DETECTOR_ENABLED', True)
AI_DETECTOR_DIR = os.environ.get(
    'AI_DETECTOR_DIR', os.path.join(BASE_DIR, 'data', 'ai_detector')
)
AI_DETECTOR_AI_THRESHOLD = float(
    os.environ.get('AI_DETECTOR_AI_THRESHOLD', '0.99')
)
AI_DETECTOR_REVIEW_THRESHOLD = float(
    os.environ.get('AI_DETECTOR_REVIEW_THRESHOLD', '0.95')
)

# ─── LLM ────────────────────────────────────────────────────────
LLM_URL = os.environ.get("LLM_URL", "http://192.168.10.125:8080/v1/chat/completions")

# ─── LLM backend: Ollama (native) или llama-server (OpenAI-совместимый) ──
# 'ollama'   — Ollama /api/chat (как раньше, запасной путь)
# 'llamacpp' — ik_llama.cpp llama-server: ~2x быстрее генерация, ~1.4–1.9x промпт.
#              Боевая конфигурация: --numa isolate -t 16 -tb 36 -c 32768, порт 8082.
LLM_BACKEND = os.environ.get("LLM_BACKEND", "ollama").strip().lower()
LLAMA_SERVER_URL = os.environ.get(
    "LLAMA_SERVER_URL", "http://192.168.10.113:8082/v1/chat/completions"
)
LLAMA_SERVER_MODEL = os.environ.get("LLAMA_SERVER_MODEL", "qwen3.6")
# Автоматический фолбэк на Ollama, если llama-server недоступен
LLM_FALLBACK_OLLAMA = _env_flag("LLM_FALLBACK_OLLAMA", True)

# ─── LLM Ollama (qwen3.6:latest) ──────────────────────────────
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://192.168.10.113:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3.6:latest")

# ─── Параметры LLM-вызовов (тюнинг скорости, логика не меняется) ──
OLLAMA_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "24h")   # не выгружать модель между сводками
LLM_CTX_LIGHT = int(os.environ.get("LLM_CTX_LIGHT", 8192))       # классификация/дедуп/очистка
# ВАЖНО (только для Ollama): все вызовы должны использовать одинаковый num_ctx —
# иначе Ollama пересоздаёт слот и перегружает 24 ГБ модели (~26 с на каждую смену).
# Для llama-server контекст задаётся один раз при запуске сервера (-c).
LLM_CTX_SUMMARY = int(os.environ.get("LLM_CTX_SUMMARY", 8192))   # экспертное резюме
LLM_BATCH_SIZE = int(os.environ.get("LLM_BATCH_SIZE", 5))        # новостей на один LLM-вызов
# при LLM_BATCH_SIZE > 10 поднимите LLM_CTX_LIGHT до 12288-16384

# ─── Ollama Embeddings (для RAG) ───────────────────────────────
OLLAMA_EMBED_URL = os.environ.get("OLLAMA_EMBED_URL", "http://192.168.10.113:11434/api/embed")
OLLAMA_EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "all-minilm")
OLLAMA_EMBED_DIMENSIONS = os.environ.get("OLLAMA_EMBED_DIMENSIONS")

# ─── ChromaDB (векторная БД для RAG) ──────────────────────────
CHROMA_PERSIST_DIR = os.environ.get(
    "CHROMA_PERSIST_DIR",
    os.path.join(BASE_DIR, "web", "chroma_db")
)

# ─── Сетевой диск ──────────────────────────────────────────────
NETWORK_SHARE_BASE = os.environ.get(
    "REPORT_SHARE_PATH",
    r"\\192.168.10.252\Public\!СВОДКИ\CC"
)
NETWORK_SHARE_USER = os.environ.get("REPORT_SHARE_USER", "Администратор")
NETWORK_SHARE_PASS = _require_env("REPORT_SHARE_PASS", "Пароль SMB-пользователя.")

# ─── Пути к ML-моделям ─────────────────────────────────────────
MODEL_PATHS = {
    'models':          os.path.join(BASE_DIR, 'models'),
    'modelsCHP':       os.path.join(BASE_DIR, 'modelsCHP'),
    'modelsSMI':       os.path.join(BASE_DIR, 'modelsSMI'),
    'models_clf2':     os.path.join(BASE_DIR, 'models_clf2'),
    'modelsCHP_clf2':  os.path.join(BASE_DIR, 'modelsCHP_clf2'),
    'modelsSMI_clf2':  os.path.join(BASE_DIR, 'modelsSMI_clf2'),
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
    'Протестное движение',
    'Контрабанда стратегических ресурсов и материалов',
    'Информационное противоборство',
]

# ─── Группы рубрик «Обзор СМИ» ─────────────────────────────────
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

# ─── Переводы рубрик ───────────────────────────────────────────
RUBRIC_TRANSLATIONS_ECONOMY = {
    'Российская экономика': 'Российская экономика',
    'Санкции': 'Санкционная политика',
    'Акции': 'Ситуация на рынке ценных бумаг',
    'Иное': 'Прочие экономические новости',
}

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

MONTH_TRANSLATIONS_NOMINATIVE = {
    'January': 'Январь', 'February': 'Февраль', 'March': 'Март',
    'April': 'Апрель', 'May': 'Май', 'June': 'Июнь',
    'July': 'Июль', 'August': 'Август', 'September': 'Сентябрь',
    'October': 'Октябрь', 'November': 'Ноябрь', 'December': 'Декабрь',
}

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
    93: 'Банки.ру', 94: 'Правительство РФ', 95: 'Президент РФ',
    96: 'ТВ Звезда', 97: 'BFM.ru', 98: 'Финам',
    99: 'CNews', 100: '3DNews', 101: 'Московские новости',
    102: 'URA.news', 103: 'Ridus', 104: 'Деловой Петербург',
    105: 'VC.ru',
}

# ─── Настройки по умолчанию (переопределяются через UI) ─────────
DEFAULT_ML_THRESHOLDS = {
    'Экономика': 0.60,
    'Обзор СМИ': 0.70,
    'ЧП': 0.65,
}

DEFAULT_TIMEOUTS = {
    'llm_classify': 1200,      # LLM-классификация (одобрение/отклонение)
    'llm_dedup': 3600,          # LLM-дедупликация заголовков
    'llm_summary': 600,        # Генерация экспертного резюме
    'llm_clean': 1200,          # Очистка текстов через LLM
    'embeddings': 360,         # Получение эмбеддингов
}

# ─── Примеры для LLM ───────────────────────────────────────────
GOOD_EXAMPLES_ECONOMICS = [
    {"caption": "Центробанк повысил ключевую ставку",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Макроэкономическое решение, влияющее на всю финансовую систему." }'},
    {"caption": "Правительство выделило 50 млрд на АПК",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Крупные государственные расходы в ключевом секторе." }'},
    {"caption": "Нефть Brent превысила $85 за баррель на фоне решений ОПЕК+",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Динамика мировых цен на нефть напрямую влияет на российский бюджет." }'},
]
BAD_EXAMPLES_ECONOMICS = [
    {"caption": "Акция на гречку в 'Пятерочке'",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Локальная маркетинговая акция ритейлера." }'},
    {"caption": "Советы финансового блогера",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Общие советы, а не новость." }'},
    {"caption": "Открытие нового магазина электроники в Саратове",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Региональное событие без макроэкономического значения." }'},
]

GOOD_EXAMPLES_SMI = [
    {"caption": "Президент подписал указ о национальных целях развития",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Решение Президента, определяющее стратегию развития страны." }'},
    {"caption": "ФСБ задержала группу, планировавшую теракт в Москве",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Деятельность спецслужб по обеспечению безопасности." }'},
    {"caption": "Россия и Китай подписали контракт на поставку газа",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Крупное международное соглашение в сфере энергетики." }'},
]
BAD_EXAMPLES_SMI = [
    {"caption": "Популярный блогер снял видео о путешествии",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Светская хроника, не имеет значения для госповестки." }'},
    {"caption": "Погода в регионах на следующей неделе",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Прогноз погоды без ЧС не относится к обзору СМИ." }'},
]

GOOD_EXAMPLES_CHP = [
    {"caption": "Взрыв на нефтеперерабатывающем заводе в Рязанской области",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Крупная техногенная авария на промышленном объекте." }'},
    {"caption": "БПЛА атаковали объекты инфраструктуры в Белгородской области",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Инцидент с БПЛА на приграничной территории." }'},
    {"caption": "ФСБ пресекла канал контрабанды оружия из Украины",
     "json_reasoning": '{ "decision": "ДА", "reasoning": "Реализация ФСБ по пресечению контрабанды." }'},
]
BAD_EXAMPLES_CHP = [
    {"caption": "Мужчина потерял кошелёк в метро",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Мелкий бытовой инцидент без жертв и разрушений." }'},
    {"caption": "Учёные предупредили о возможном наводнении через месяц",
     "json_reasoning": '{ "decision": "НЕТ", "reasoning": "Прогноз, а не свершившееся происшествие." }'},
]
