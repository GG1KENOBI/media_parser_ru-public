"""
Диагностика RAG: запустить на рабочей машине, где доступны Ollama и ChromaDB.
Показывает что хранится в ChromaDB и как работает поиск.

Использование:
    python test_rag_diagnostics.py

Или отдельные тесты:
    python test_rag_diagnostics.py stats        # Статистика ChromaDB
    python test_rag_diagnostics.py sample        # Показать примеры записей
    python test_rag_diagnostics.py search "текст" # Поиск похожих
    python test_rag_diagnostics.py compare "текст" # Сравнить ДО и ПОСЛЕ фикса
    python test_rag_diagnostics.py body_check     # Найти «тела новостей» в индексе
"""

import os
import sys
import re
import json

# Добавляем корень проекта в PYTHONPATH
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chromadb
import requests

# ─── Настройки (из web/config.py) ──────────────────────────────
CHROMA_PERSIST_DIR = os.environ.get(
    "CHROMA_PERSIST_DIR",
    os.path.join(os.path.dirname(__file__), "web", "chroma_db")
)
OLLAMA_EMBED_URL = os.environ.get("OLLAMA_EMBED_URL", "http://192.168.10.113:11434/api/embed")
OLLAMA_EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "all-minilm")

# ─── Стоп-слова и фильтры (из rag.py) ─────────────────────────
_RU_STOP_WORDS = {
    'этот', 'быть', 'весь', 'свой', 'который', 'также', 'после',
    'будет', 'были', 'было', 'более', 'через', 'когда', 'между',
    'стал', 'года', 'всех', 'могут', 'может', 'этого', 'того',
    'около', 'перед', 'время', 'другой', 'сообщил', 'сообщили',
    'сообщает', 'рассказал', 'данным', 'словам', 'отметил',
    'заявил', 'добавил', 'уточнил', 'пояснил', 'отметила',
    'сказал', 'написал', 'говорится', 'передает', 'ведомства',
    'пресс', 'службе', 'источник', 'собеседник',
}

_BODY_TEXT_STARTS = (
    'в нем ', 'по словам', 'как сообщает', 'как передает', 'как пишет',
    'по данным', 'об этом', 'уточняется', 'ранее сообщалось',
    'по его словам', 'по ее словам', 'по их словам',
    'между тем', 'кроме того', 'помимо этого', 'также ',
    'напомним', 'известно, что', 'стоит отметить',
    'фотографии и видео', 'сотрудники ведомства',
    'в пресс-службе', 'в нем отмечается', 'при этом ',
    'как уточняется', 'как указывается', 'как отмечается',
)

# Паттерн настоящего заголовка: "Текст (Источник, HH:MM)"
_HEADLINE_SOURCE_RE = re.compile(
    r'\([А-Яа-яA-Za-z][А-Яа-яA-Za-z .\-]+,\s*\d{1,2}[:\-]\d{2}'
)

# Названия секций из DOCX
_SECTION_NAMES = {
    'террористические проявления', 'прочие криминальные проявления',
    'паводковая обстановка', 'происшествия на объектах промышленности',
    'реализации на основе материалов фсб', 'пожары',
    'происшествия на авиационном транспорте',
    'происшествия на автомобильном транспорте',
    'происшествия на железнодорожном транспорте',
    'происшествия на водном транспорте',
    'происшествия на объектах коммунального хозяйства',
    'происшествия на приграничных с украиной территориях',
    'происшествия, связанные с беспилотными летательными аппаратами',
    'прочие чп', 'прочие происшествия',
}


def _is_real_headline(text):
    """Настоящий заголовок содержит (Источник, время)."""
    return bool(_HEADLINE_SOURCE_RE.search(text))


def _is_junk_entry(text):
    """Проверяет, является ли запись мусором (не заголовком)."""
    text_stripped = text.strip()
    text_lower = text_stripped.lower()

    if text_lower in _SECTION_NAMES:
        return True
    if len(text_stripped) < 50 and not _HEADLINE_SOURCE_RE.search(text_stripped):
        return True
    for indicator in _BODY_TEXT_STARTS:
        if text_lower.startswith(indicator):
            return True
    if text_lower.startswith('«') and '»' in text_lower[:60]:
        inner = text_lower[1:text_lower.index('»')]
        if len(inner) > 40:
            return True
    if re.search(r'\bч\.\s*\d+\s*ст\.', text_lower):
        return True
    if len(text_stripped) > 200 and not _HEADLINE_SOURCE_RE.search(text_stripped):
        return True
    return False


def _extract_keywords(text):
    words = set(re.findall(r'[а-яёa-z]{4,}', text.lower()))
    return words - _RU_STOP_WORDS


def get_embedding(text):
    """Получить эмбеддинг через Ollama."""
    try:
        resp = requests.post(
            OLLAMA_EMBED_URL,
            json={"model": OLLAMA_EMBED_MODEL, "input": [text]},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        embs = data.get('embeddings') or data.get('embedding')
        if embs and isinstance(embs[0], list):
            return embs[0]
        return embs
    except Exception as e:
        print(f"  ❌ Ollama недоступна: {e}")
        return None


def get_collection():
    """Открыть ChromaDB коллекцию."""
    if not os.path.exists(CHROMA_PERSIST_DIR):
        print(f"❌ Директория ChromaDB не найдена: {CHROMA_PERSIST_DIR}")
        sys.exit(1)
    client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    try:
        coll = client.get_collection("report_headlines")
    except Exception:
        print("❌ Коллекция 'report_headlines' не найдена в ChromaDB")
        sys.exit(1)
    return coll


# ═══ Тест 1: Статистика ═══════════════════════════════════════
def test_stats():
    print("=" * 60)
    print("📊 СТАТИСТИКА ChromaDB")
    print("=" * 60)
    coll = get_collection()
    total = coll.count()
    print(f"  Всего записей: {total}")
    print(f"  Путь к БД:     {CHROMA_PERSIST_DIR}")

    # По типам отчётов
    for rt in ['ЧП', 'Экономика', 'Обзор СМИ']:
        try:
            res = coll.get(where={"report_type": rt}, include=[])
            cnt = len(res['ids']) if res['ids'] else 0
            print(f"  {rt}: {cnt}")
        except Exception:
            print(f"  {rt}: ?")

    print()


# ═══ Тест 2: Примеры записей ══════════════════════════════════
def test_sample():
    print("=" * 60)
    print("📋 ПРИМЕРЫ ЗАПИСЕЙ В CHROMADB (первые 20)")
    print("=" * 60)
    coll = get_collection()
    res = coll.get(limit=20, include=['documents', 'metadatas'])

    for i, (doc_id, doc, meta) in enumerate(zip(res['ids'], res['documents'], res['metadatas'])):
        is_junk = _is_junk_entry(doc)
        is_headline = _is_real_headline(doc)
        if is_junk:
            marker = "  ⚠️ МУСОР"
        elif is_headline:
            marker = "  ✅ ОК   "
        else:
            marker = "  🔶 ???  "
        print(f"\n  [{i+1}]{marker}")
        print(f"     Текст:   {doc[:120]}...")
        print(f"     Рубрика: {meta.get('rubric', '?')}")
        print(f"     Дата:    {meta.get('report_date', '?')}")
        print(f"     Тип:     {meta.get('report_type', '?')}")
    print()


# ═══ Тест 3: Поиск ════════════════════════════════════════════
def test_search(query, report_type='ЧП'):
    print("=" * 60)
    print(f"🔍 ПОИСК: «{query}»")
    print(f"   Тип отчёта: {report_type}")
    print("=" * 60)
    coll = get_collection()

    emb = get_embedding(query)
    if not emb:
        print("  ❌ Не удалось получить эмбеддинг. Ollama доступна?")
        return

    print(f"  ✅ Эмбеддинг получен, размерность: {len(emb)}")

    where_filter = {"report_type": report_type} if report_type else None
    results = coll.query(
        query_embeddings=[emb],
        n_results=10,
        where=where_filter,
        include=['metadatas', 'distances', 'documents'],
    )

    if not results['ids'][0]:
        print("  Ничего не найдено.")
        return

    query_kw = _extract_keywords(query)
    print(f"  Ключевые слова запроса: {sorted(query_kw)}")
    print()

    for i, (meta, dist, doc) in enumerate(zip(
        results['metadatas'][0], results['distances'][0], results['documents'][0]
    )):
        sim = round(1.0 - dist, 3)
        headline = meta.get('headline', doc[:100])
        result_kw = _extract_keywords(headline)
        common = query_kw & result_kw
        overlap = len(common) / max(1, min(len(query_kw), len(result_kw))) if query_kw else 0

        is_junk = _is_junk_entry(headline)
        kw_fail = overlap < 0.1 and sim < 0.85
        would_filter = is_junk or kw_fail

        status = "❌ ОТСЕЯН" if would_filter else "✅ ОК    "
        reason = ""
        if is_junk:
            reason = " [мусор: секция/тело/дубль]"
        elif kw_fail:
            reason = f" [нет общих слов, sim={sim}<0.85]"

        print(f"  {status} sim={sim:.3f} overlap={overlap:.1%}{reason}")
        print(f"           {headline[:120]}")
        if common:
            print(f"           общие слова: {sorted(common)}")
        print(f"           рубрика: {meta.get('rubric', '?')}  дата: {meta.get('report_date', '?')}")
        print()


# ═══ Тест 4: Сравнение ДО и ПОСЛЕ ═════════════════════════════
def test_compare(query, report_type='ЧП'):
    print("=" * 60)
    print(f"⚖️  СРАВНЕНИЕ: «{query}»")
    print("=" * 60)
    coll = get_collection()

    emb = get_embedding(query)
    if not emb:
        print("  ❌ Ollama недоступна")
        return

    where_filter = {"report_type": report_type} if report_type else None
    results = coll.query(
        query_embeddings=[emb],
        n_results=10,
        where=where_filter,
        include=['metadatas', 'distances', 'documents'],
    )

    if not results['ids'][0]:
        print("  Ничего не найдено.")
        return

    query_kw = _extract_keywords(query)

    before = []  # Что было (без фильтра)
    after = []   # Что будет (с фильтром)

    for meta, dist, doc in zip(
        results['metadatas'][0], results['distances'][0], results['documents'][0]
    ):
        sim = round(1.0 - dist, 3)
        headline = meta.get('headline', doc[:100])
        if sim < 0.5:
            continue

        entry = {
            'headline': headline[:100],
            'sim': sim,
            'rubric': meta.get('rubric', ''),
            'date': meta.get('report_date', ''),
        }
        before.append(entry)

        result_kw = _extract_keywords(headline)
        overlap = len(query_kw & result_kw) / max(1, min(len(query_kw), len(result_kw))) if query_kw else 0
        if not (overlap < 0.1 and sim < 0.85):
            after.append(entry)

    print(f"\n  📌 ДО фикса ({len(before)} результатов):")
    for e in before[:5]:
        print(f"     {e['sim']:.0%} {e['headline']}")
        print(f"         ({e['rubric']}  {e['date']})")

    print(f"\n  📌 ПОСЛЕ фикса ({len(after)} результатов):")
    for e in after[:5]:
        print(f"     {e['sim']:.0%} {e['headline']}")
        print(f"         ({e['rubric']}  {e['date']})")

    filtered = len(before) - len(after)
    if filtered:
        print(f"\n  → Отфильтровано: {filtered} нерелевантных результатов")
    else:
        print(f"\n  → Все результаты прошли фильтр (ОК)")
    print()


# ═══ Тест 5: Подсчёт мусора в индексе ═════════════════════════
def test_body_check():
    print("=" * 60)
    print("🔎 АНАЛИЗ КАЧЕСТВА ИНДЕКСА")
    print("=" * 60)
    coll = get_collection()
    total = coll.count()

    batch_size = 500
    junk_count = 0
    headline_count = 0
    unknown_count = 0
    duplicate_count = 0
    seen_headlines = set()
    junk_examples = []
    dup_examples = []

    for offset in range(0, total, batch_size):
        batch = coll.get(
            limit=batch_size,
            offset=offset,
            include=['documents'],
        )
        if not batch['documents']:
            break
        for doc in batch['documents']:
            norm = doc.strip().lower()
            if norm in seen_headlines:
                duplicate_count += 1
                if len(dup_examples) < 5:
                    dup_examples.append(doc[:100])
                continue
            seen_headlines.add(norm)

            if _is_junk_entry(doc):
                junk_count += 1
                if len(junk_examples) < 10:
                    junk_examples.append(doc[:120])
            elif _is_real_headline(doc):
                headline_count += 1
            else:
                unknown_count += 1

    removable = junk_count + duplicate_count
    print(f"  Всего записей:       {total}")
    print(f"  Настоящие заголовки: {headline_count} ({headline_count/max(total,1)*100:.1f}%)")
    print(f"  Мусор (секции/тела): {junk_count} ({junk_count/max(total,1)*100:.1f}%)")
    print(f"  Дубликаты:           {duplicate_count} ({duplicate_count/max(total,1)*100:.1f}%)")
    print(f"  Неопознанные:        {unknown_count}")
    print(f"  ─────────────────────")
    print(f"  МОЖНО УДАЛИТЬ:       {removable} ({removable/max(total,1)*100:.1f}%)")
    print(f"  ОСТАНЕТСЯ:           {total - removable}")

    if junk_examples:
        print(f"\n  Примеры мусора:")
        for i, ex in enumerate(junk_examples, 1):
            print(f"    {i}. {ex}...")
    if dup_examples:
        print(f"\n  Примеры дубликатов:")
        for i, ex in enumerate(dup_examples, 1):
            print(f"    {i}. {ex}...")
    print()


# ═══ Главная ═══════════════════════════════════════════════════
if __name__ == '__main__':
    args = sys.argv[1:]

    if not args:
        print("Диагностика RAG-подсистемы GeNA 2.0")
        print(f"ChromaDB: {CHROMA_PERSIST_DIR}")
        print(f"Ollama:   {OLLAMA_EMBED_URL} ({OLLAMA_EMBED_MODEL})")
        print()
        test_stats()
        test_sample()
        test_body_check()

        # Тестовые запросы — те самые что давали мусор
        test_queries = [
            "Водителей в Москве призвали не торопиться менять резину на летнюю",
            "Аэропорт Казани закрыли для полётов утром 11 марта",
            "Губернатор Севастополя сообщил о последствиях атаки ВСУ",
            "Крыша склада обрушилась в Петропавловске-Камчатском",
        ]
        for q in test_queries:
            test_compare(q)

    elif args[0] == 'stats':
        test_stats()
    elif args[0] == 'sample':
        test_sample()
    elif args[0] == 'body_check':
        test_body_check()
    elif args[0] == 'search' and len(args) > 1:
        rt = args[2] if len(args) > 2 else 'ЧП'
        test_search(args[1], rt)
    elif args[0] == 'compare' and len(args) > 1:
        rt = args[2] if len(args) > 2 else 'ЧП'
        test_compare(args[1], rt)
    else:
        print(__doc__)
