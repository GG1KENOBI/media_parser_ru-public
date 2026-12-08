"""
RAG-сервис: индексация прошлых DOCX-отчётов и поиск похожих новостей.
Сканирует директорию со сводками, извлекает заголовки.
Эмбеддинги хранятся в ChromaDB (векторная БД), метаданные — в SQLite.
Использует Ollama Embeddings через ChromaDB EmbeddingFunction.
"""

import os
import re
import time
import logging
import traceback
from difflib import SequenceMatcher

import requests as http_requests
from docx import Document as DocxDocument
import chromadb


_EMBED_TIMEOUT = None
_EMBED_FAIL_UNTIL = 0.0


def _get_embed_timeout():
    """Получает таймаут эмбеддингов из настроек (кэшируется после первого успеха)."""
    global _EMBED_TIMEOUT
    if _EMBED_TIMEOUT is not None:
        return _EMBED_TIMEOUT
    try:
        from ..database import AppSettings
        from ..config import DEFAULT_TIMEOUTS
        timeouts = AppSettings.get('timeouts', DEFAULT_TIMEOUTS)
        val = int(timeouts.get('embeddings', 120))
        _EMBED_TIMEOUT = val
        if val != 120:
            logging.getLogger('pipeline').info('Таймаут embeddings = %d сек (из настроек)', val)
        return val
    except Exception as e:
        logging.getLogger('pipeline').warning('Не удалось прочитать таймаут embeddings из БД: %s — дефолт 120', e)
        return 120


def prime_embed_timeout():
    """Заполняет кэш таймаута; вызывается при старте внутри app context."""
    return _get_embed_timeout()

from ..config import (
    NETWORK_SHARE_BASE, OLLAMA_EMBED_URL, OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_DIMENSIONS, CHROMA_PERSIST_DIR,
)


def _normalize(text):
    """Нормализация текста для сравнения."""
    text = text.lower().strip()
    text = re.sub(r'[«»"\'""„]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text


# ─── Стоп-слова и фильтрация ──────────────────────────────────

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

# Регулярка для паттерна настоящего заголовка из сводки:
# "Текст (Источник, HH:MM)" или "Текст (Источник, DD-MM-YYYY HH:MM:SS)"
# или "Текст (РБК, 18.04)" или "Текст (ТАСС, 18.04.2022)"
_HEADLINE_SOURCE_RE = re.compile(
    r'\([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+,\s*\d{1,4}[\-:./]\d{2}'
)

# Служебные строки, которые не должны становиться рубриками или заголовками
_SKIP_PHRASES = [
    'по состоянию на', 'подготовлено', 'утверждаю',
    'оглавление', 'содержание', 'стр.',
    'негативной информации', 'не выявлено',
    'а н а л и з', 'а  н  а  л  и  з',
    'орфография и стилистика',
    'реализации на основе материалов',
]

# Названия рубрик/секций из DOCX — не являются заголовками новостей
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
    """
    Определяет, является ли текст настоящим заголовком новости из сводки.
    Настоящие заголовки имеют формат: «Текст (Источник, HH:MM)».
    """
    return bool(_HEADLINE_SOURCE_RE.search(text))


def _is_junk_entry(text):
    """
    Проверяет, является ли запись в ChromaDB мусором (не заголовком новости).
    Используется для query-time фильтрации и для очистки индекса.
    """
    text_stripped = text.strip()
    text_lower = text_stripped.lower()

    # 1. Названия секций/рубрик
    if text_lower in _SECTION_NAMES:
        return True

    # 2. Короткий текст без источника в скобках — скорее всего название рубрики
    if len(text_stripped) < 50 and not _HEADLINE_SOURCE_RE.search(text_stripped):
        return True

    # 3. Тело статьи — начинается с индикатора
    body_starts = (
        'в нем ', 'по словам', 'как сообщает', 'как передает', 'как пишет',
        'по данным', 'об этом', 'уточняется', 'ранее сообщалось',
        'по его словам', 'по ее словам', 'по их словам',
        'между тем', 'кроме того', 'помимо этого', 'также ',
        'напомним', 'известно, что', 'стоит отметить',
        'фотографии и видео', 'сотрудники ведомства',
        'в пресс-службе', 'в нем отмечается', 'при этом ',
        'как уточняется', 'как указывается', 'как отмечается',
    )
    for indicator in body_starts:
        if text_lower.startswith(indicator):
            return True

    # 4. Длинная цитата в начале — тело статьи
    if text_lower.startswith('«') and '»' in text_lower[:60]:
        inner = text_lower[1:text_lower.index('»')]
        if len(inner) > 40:
            return True

    # 5. Тело статьи — содержит ссылки на статьи УК/ч./ст.
    if re.search(r'\bч\.\s*\d+\s*ст\.', text_lower):
        return True

    # 6. Длинный текст (> 200 символов) без источника — тело статьи
    if len(text_stripped) > 200 and not _HEADLINE_SOURCE_RE.search(text_stripped):
        return True

    return False


# Обратная совместимость (используется в classifier.py)
_is_body_text = _is_junk_entry


def _extract_keywords(text):
    """Извлекает ключевые слова (≥4 символов) для проверки тематического пересечения."""
    words = set(re.findall(r'[а-яёa-z]{4,}', text.lower()))
    return words - _RU_STOP_WORDS


# ─── Ollama Embedding Function для ChromaDB ────────────────────

_embed_url_resolved = None  # кэш рабочего URL
_embed_dimensions = int(OLLAMA_EMBED_DIMENSIONS) if OLLAMA_EMBED_DIMENSIONS else None


def _zero_embedding():
    """Возвращает нулевой вектор подходящей размерности."""
    return [0.0] * (_embed_dimensions or 384)


class OllamaEmbeddingFunction(chromadb.EmbeddingFunction):
    """Embedding function на базе Ollama для ChromaDB."""

    BATCH_SIZE = 64

    def __call__(self, input):
        """input: list[str] → list[list[float]]"""
        results = []
        for i in range(0, len(input), self.BATCH_SIZE):
            chunk = input[i:i + self.BATCH_SIZE]
            batch_embs = _get_embeddings_batch(chunk)
            if batch_embs and len(batch_embs) == len(chunk):
                results.extend(batch_embs)
            else:
                # Fallback: нулевые векторы для неудачных батчей
                for _ in chunk:
                    results.append(_zero_embedding())
        return results


def _get_embedding_raw(text, timeout=None):
    """
    Получает вектор через Ollama API (один текст).
    Пробует /api/embed (новый), затем /api/embeddings (старый).
    """
    result = _get_embeddings_batch([text], timeout=timeout)
    return result[0] if result else None


def _get_embeddings_batch(texts, timeout=None):
    """
    Получает векторы для списка текстов через Ollama API за один HTTP-запрос.
    Возвращает list[list[float]] или None при ошибке.

    После сетевой ошибки на 5 минут включается «предохранитель»: следующие
    вызовы сразу возвращают None, чтобы сводка не висела на каждом заголовке.
    """
    global _embed_url_resolved, _embed_dimensions, _EMBED_FAIL_UNTIL

    if not texts:
        return []
    if _EMBED_FAIL_UNTIL and time.time() < _EMBED_FAIL_UNTIL:
        return None

    if _embed_url_resolved:
        urls = [_embed_url_resolved]
    else:
        urls = [OLLAMA_EMBED_URL]
        if OLLAMA_EMBED_URL.endswith('/api/embed'):
            urls.append(OLLAMA_EMBED_URL + 'dings')
        elif OLLAMA_EMBED_URL.endswith('/api/embeddings'):
            urls.append(OLLAMA_EMBED_URL.replace('/api/embeddings', '/api/embed'))

    for url in urls:
        try:
            payload = {"model": OLLAMA_EMBED_MODEL, "input": texts}
            if _embed_dimensions:
                payload["dimensions"] = _embed_dimensions

            resp = http_requests.post(
                url,
                json=payload,
                timeout=timeout or _get_embed_timeout(),
            )
            resp.raise_for_status()
            data = resp.json()
            embeddings = data.get('embeddings') or data.get('embedding')
            if embeddings:
                _embed_url_resolved = url
                _EMBED_FAIL_UNTIL = 0.0
                # Ollama /api/embed с batch → list[list[float]]
                if isinstance(embeddings[0], list):
                    _embed_dimensions = len(embeddings[0])
                    return embeddings
                # Один текст — вернулся как плоский вектор
                _embed_dimensions = len(embeddings)
                return [embeddings]
        except Exception as e:
            if url == urls[-1]:
                _EMBED_FAIL_UNTIL = time.time() + 300
                print(f"[RAG] Ошибка получения эмбеддингов (batch {len(texts)}): {e}")
    return None


def _embeddings_available():
    """Проверяет, доступен ли Ollama Embedding сервис."""
    try:
        test = _get_embedding_raw("тест")
        return test is not None and len(test) > 0
    except Exception:
        return False


# ─── ChromaDB клиент ───────────────────────────────────────────

_chroma_client = None
_chroma_collection = None


def _get_chroma_collection():
    """Возвращает (или создаёт) ChromaDB коллекцию для RAG-индекса."""
    global _chroma_client, _chroma_collection

    if _chroma_collection is not None:
        return _chroma_collection

    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    _chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)

    embed_fn = OllamaEmbeddingFunction() if _embeddings_available() else None

    _chroma_collection = _chroma_client.get_or_create_collection(
        name="report_headlines",
        embedding_function=embed_fn,
        metadata={"hnsw:space": "cosine"},
    )
    return _chroma_collection


def reset_chroma_collection():
    """Сбрасывает кэш коллекции (после реиндексации)."""
    global _chroma_collection
    _chroma_collection = None


# ─── Сканирование и индексация ──────────────────────────────────

def scan_report_directory(base_path=None, progress_callback=None):
    """
    Рекурсивно сканирует директорию с DOCX-отчётами.
    Извлекает заголовки новостей, сохраняет эмбеддинги в ChromaDB.
    """
    if base_path is None:
        base_path = NETWORK_SHARE_BASE

    if not os.path.exists(base_path):
        return {'error': f'Путь не найден: {base_path}', 'files': 0, 'entries': 0}

    if progress_callback is None:
        progress_callback = lambda *a: None

    use_embeddings = _embeddings_available()
    if use_embeddings:
        progress_callback(0, f'Эмбеддинги доступны ({OLLAMA_EMBED_MODEL}). Начинаем сканирование…')
    else:
        progress_callback(0, 'Эмбеддинги недоступны — индексация без векторов (текстовый fallback)')

    collection = _get_chroma_collection()

    # Получаем уже проиндексированные файлы
    indexed_files = set()
    try:
        existing = collection.get(include=['metadatas'])
        if existing and existing['metadatas']:
            for meta in existing['metadatas']:
                if meta and 'file_path' in meta:
                    indexed_files.add(meta['file_path'])
    except Exception:
        pass

    # Собираем все docx файлы
    docx_files = []
    for root, dirs, files in os.walk(base_path):
        for fname in files:
            if fname.lower().endswith('.docx') and not fname.startswith('~$'):
                docx_files.append(os.path.join(root, fname))

    total_files = len(docx_files)
    total_entries = 0
    batch_ids = []
    batch_docs = []
    batch_metas = []
    batch_embeds = []

    for file_idx, fpath in enumerate(docx_files):
        pct = int((file_idx / max(total_files, 1)) * 100)
        progress_callback(pct, f'Сканирование: {file_idx + 1}/{total_files} файлов…')

        if fpath in indexed_files:
            continue

        fname = os.path.basename(fpath)
        report_type = _detect_report_type(fname)
        report_date = _extract_date_from_path(fpath)

        try:
            entries = _extract_headlines_from_docx(fpath, report_type, report_date)
            for entry_idx, entry in enumerate(entries):
                headline = entry['headline']
                doc_id = f"{fpath}::{entry_idx}"

                meta = {
                    'headline': headline,
                    'rubric': entry.get('rubric', ''),
                    'report_type': report_type,
                    'report_date': report_date,
                    'source_name': entry.get('source', ''),
                    'file_path': fpath,
                }

                batch_ids.append(doc_id)
                batch_docs.append(headline)
                batch_metas.append(meta)
                total_entries += 1

                # Пакетная вставка каждые 32 записи
                if len(batch_ids) >= 32:
                    if use_embeddings:
                        embs = _get_embeddings_batch(batch_docs)
                        if embs and len(embs) == len(batch_docs):
                            batch_embeds = embs
                        else:
                            batch_embeds = None
                    else:
                        batch_embeds = None
                    _flush_batch(collection, batch_ids, batch_docs, batch_metas, batch_embeds)
                    batch_ids.clear()
                    batch_docs.clear()
                    batch_metas.clear()
                    batch_embeds.clear()

        except Exception as e:
            print(f"Ошибка обработки {fpath}: {e}")
            traceback.print_exc()
            continue

    # Дозаписываем остаток
    if batch_ids:
        if use_embeddings:
            embs = _get_embeddings_batch(batch_docs)
            if embs and len(embs) == len(batch_docs):
                batch_embeds = embs
            else:
                batch_embeds = None
        else:
            batch_embeds = None
        _flush_batch(collection, batch_ids, batch_docs, batch_metas, batch_embeds)

    total_in_db = collection.count()
    progress_callback(100,
        f'Готово: {total_files} файлов, {total_entries} новых заголовков '
        f'(всего в ChromaDB: {total_in_db})')

    return {
        'files': total_files,
        'entries': total_entries,
        'total_in_db': total_in_db,
        'with_embeddings': total_in_db,
        'embed_model': OLLAMA_EMBED_MODEL if use_embeddings else None,
    }


def full_reindex(base_path=None, progress_callback=None):
    """
    Полная переиндексация: удаляет все данные из ChromaDB и сканирует заново.
    Используется при изменении логики извлечения заголовков.
    """
    if progress_callback is None:
        progress_callback = lambda *a: None

    progress_callback(0, 'Удаление старого индекса…')

    global _chroma_client, _chroma_collection
    try:
        if _chroma_client is None:
            os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
            _chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
        _chroma_client.delete_collection("report_headlines")
        _chroma_collection = None
        progress_callback(5, 'Старый индекс удалён. Начинаем сканирование…')
    except Exception as e:
        progress_callback(5, f'Коллекция не найдена (ОК): {e}. Начинаем сканирование…')
        _chroma_collection = None

    return scan_report_directory(base_path=base_path, progress_callback=progress_callback)


def _flush_batch(collection, ids, docs, metas, embeddings=None):
    """Вставляет пакет в ChromaDB."""
    try:
        kwargs = {
            'ids': list(ids),
            'documents': list(docs),
            'metadatas': list(metas),
        }
        if embeddings:
            kwargs['embeddings'] = list(embeddings)
        collection.upsert(**kwargs)
    except Exception as e:
        print(f"[RAG] Ошибка записи в ChromaDB: {e}")
        traceback.print_exc()


def reindex_embeddings(progress_callback=None):
    """
    Перегенерирует эмбеддинги для всех записей в ChromaDB.
    Полезно при смене модели эмбеддингов.
    """
    if progress_callback is None:
        progress_callback = lambda *a: None

    if not _embeddings_available():
        return {'error': 'Ollama embedding сервис недоступен', 'updated': 0}

    collection = _get_chroma_collection()
    total = collection.count()

    if total == 0:
        return {'error': 'Индекс пуст — сначала запустите сканирование', 'updated': 0}

    updated = 0
    batch_size = 100
    offset = 0

    while offset < total:
        pct = int((offset / max(total, 1)) * 100)
        progress_callback(pct, f'Эмбеддинги: {offset}/{total}…')

        batch = collection.get(
            limit=batch_size,
            offset=offset,
            include=['documents', 'metadatas'],
        )

        if not batch['ids']:
            break

        batch_embs = _get_embeddings_batch(batch['documents'])
        new_embeds = []
        if batch_embs and len(batch_embs) == len(batch['documents']):
            for emb in batch_embs:
                if emb and any(v != 0.0 for v in emb[:5]):
                    new_embeds.append(emb)
                    updated += 1
                else:
                        new_embeds.append(_zero_embedding())
        else:
                    new_embeds = [_zero_embedding() for _ in batch['documents']]

        collection.update(
            ids=batch['ids'],
            embeddings=new_embeds,
        )

        offset += len(batch['ids'])

    reset_chroma_collection()
    progress_callback(100, f'Готово: обновлено {updated} из {total}')
    return {'updated': updated, 'total': total}


# ─── Поиск похожих ──────────────────────────────────────────────

def find_similar_from_reports(headline, report_type=None, top_n=5, threshold=0.5):
    """
    Находит top-N похожих новостей из ChromaDB.

    Стратегия:
    1) Если Ollama доступна — ChromaDB векторный поиск (cosine distance)
    2) Иначе — fallback на текстовый поиск ChromaDB + SequenceMatcher

    threshold: минимальный порог схожести (0..1).
    Returns: list of dicts (может быть пуст если нет достаточно похожих).
    """
    collection = _get_chroma_collection()

    if collection.count() == 0:
        return []

    query_emb = _get_embedding_raw(headline)

    if query_emb:
        return _search_by_embedding(collection, query_emb, headline, report_type, top_n, threshold)
    else:
        return _search_by_text(collection, headline, report_type, top_n, threshold)


def _search_by_embedding(collection, query_emb, headline, report_type, top_n, threshold):
    """Векторный поиск через ChromaDB."""
    where_filter = {"report_type": report_type} if report_type else None

    try:
        results = collection.query(
            query_embeddings=[query_emb],
            n_results=min(top_n * 2, 20),
            where=where_filter,
            include=['metadatas', 'distances'],
        )
    except Exception as e:
        print(f"[RAG] Ошибка поиска ChromaDB: {e}")
        return _search_by_text(collection, headline, report_type, top_n, threshold)

    if not results or not results['ids'] or not results['ids'][0]:
        return []

    query_kw = _extract_keywords(headline)

    scored = []
    for meta, distance in zip(results['metadatas'][0], results['distances'][0]):
        # ChromaDB cosine distance → similarity: sim = 1 - distance
        similarity = 1.0 - distance
        if similarity < threshold:
            continue

        result_headline = meta.get('headline', '')

        # Фильтр 1: пропускаем мусорные записи (секции, тела статей)
        if _is_junk_entry(result_headline):
            continue

        # Фильтр 2: проверяем пересечение ключевых слов (защита от «похоже по жанру»)
        if query_kw:
            result_kw = _extract_keywords(result_headline)
            overlap = len(query_kw & result_kw) / max(1, min(len(query_kw), len(result_kw)))
            if overlap < 0.1 and similarity < 0.85:
                continue

        scored.append({
            'headline': result_headline,
            'rubric': meta.get('rubric', ''),
            'report_type': meta.get('report_type', ''),
            'report_date': meta.get('report_date', ''),
            'similarity': round(similarity, 3),
        })

    return scored[:top_n]


def _search_by_text(collection, headline, report_type, top_n, threshold):
    """Fallback: текстовый поиск через ChromaDB + SequenceMatcher."""
    where_filter = {"report_type": report_type} if report_type else None

    try:
        results = collection.query(
            query_texts=[headline],
            n_results=min(top_n * 4, 50),
            where=where_filter,
            include=['metadatas', 'documents'],
        )
    except Exception:
        return []

    if not results or not results['ids'] or not results['ids'][0]:
        return []

    headline_norm = _normalize(headline)
    scored = []
    for meta, doc in zip(results['metadatas'][0], results['documents'][0]):
        result_headline = meta.get('headline', doc)
        if _is_junk_entry(result_headline):
            continue
        sim = SequenceMatcher(None, headline_norm, _normalize(doc)).ratio()
        if sim >= threshold:
            scored.append({
                'headline': result_headline,
                'rubric': meta.get('rubric', ''),
                'report_type': meta.get('report_type', ''),
                'report_date': meta.get('report_date', ''),
                'similarity': round(sim, 3),
            })

    scored.sort(key=lambda x: x['similarity'], reverse=True)
    return scored[:top_n]


# ─── Статистика ─────────────────────────────────────────────────

def get_rag_stats(light=False):
    """Возвращает статистику ChromaDB индекса.

    light=True — только общий count() без полных выборок по типам:
    используется в /health, чтобы не блокировать потоки на большом индексе.
    """
    collection = _get_chroma_collection()
    total = collection.count()

    by_type = {}
    if not light:
        for rt in ['Экономика', 'Обзор СМИ', 'ЧП']:
            try:
                res = collection.get(where={"report_type": rt}, include=[])
                by_type[rt] = len(res['ids']) if res['ids'] else 0
            except Exception:
                by_type[rt] = 0

    return {
        'total': total,
        'with_embeddings': total,
        'by_type': by_type,
    }


def cleanup_index(progress_callback=None):
    """
    Быстрая очистка ChromaDB: удаляет мусорные записи (секции, тела статей, дубликаты).
    НЕ требует DOCX/Ollama — работает только с ChromaDB.
    """
    if progress_callback is None:
        progress_callback = lambda *a: None

    collection = _get_chroma_collection()
    total = collection.count()

    if total == 0:
        return {'error': 'Индекс пуст', 'deleted': 0}

    batch_size = 500
    ids_to_delete = []
    seen_headlines = set()  # для дедупликации
    stats = {'junk': 0, 'duplicates': 0, 'kept': 0}

    for offset in range(0, total, batch_size):
        pct = int((offset / max(total, 1)) * 100)
        progress_callback(pct, f'Анализ: {offset}/{total}…')

        batch = collection.get(
            limit=batch_size,
            offset=offset,
            include=['documents', 'metadatas'],
        )

        if not batch['ids']:
            break

        for doc_id, doc, meta in zip(batch['ids'], batch['documents'], batch['metadatas']):
            headline = (meta or {}).get('headline', doc or '')

            # Мусор: секции, тела статей, короткие фрагменты
            if _is_junk_entry(headline):
                ids_to_delete.append(doc_id)
                stats['junk'] += 1
                continue

            # Дубликат: тот же заголовок уже есть
            headline_key = _normalize(headline)
            if headline_key in seen_headlines:
                ids_to_delete.append(doc_id)
                stats['duplicates'] += 1
                continue

            seen_headlines.add(headline_key)
            stats['kept'] += 1

    # Удаляем пачками по 5000 (лимит ChromaDB)
    progress_callback(80, f'Удаление {len(ids_to_delete)} записей…')
    delete_batch_size = 5000
    for i in range(0, len(ids_to_delete), delete_batch_size):
        chunk = ids_to_delete[i:i + delete_batch_size]
        try:
            collection.delete(ids=chunk)
        except Exception as e:
            print(f"[RAG] Ошибка удаления: {e}")

    reset_chroma_collection()

    remaining = collection.count()
    progress_callback(100,
        f'Готово: удалено {len(ids_to_delete)} записей '
        f'(мусор: {stats["junk"]}, дубликаты: {stats["duplicates"]}). '
        f'Осталось: {remaining}')

    return {
        'deleted': len(ids_to_delete),
        'junk_removed': stats['junk'],
        'duplicates_removed': stats['duplicates'],
        'remaining': remaining,
        'original': total,
    }


# ─── Вспомогательные ────────────────────────────────────────────

def _detect_report_type(filename):
    """Определяет тип отчёта по имени файла."""
    fname_lower = filename.lower()
    if 'чп' in fname_lower or 'чс' in fname_lower or 'происшеств' in fname_lower:
        return 'ЧП'
    if 'обзор' in fname_lower or 'сми' in fname_lower:
        return 'Обзор СМИ'
    if 'эконом' in fname_lower:
        return 'Экономика'
    return 'Экономика'


def _extract_date_from_path(filepath):
    """Извлекает дату из пути: .../дд.мм.гггг/... """
    match = re.search(r'(\d{2}\.\d{2}\.\d{4})', filepath)
    return match.group(1) if match else ''


def _extract_headlines_from_docx(filepath, report_type, report_date):
    """Извлекает заголовки новостей из DOCX-файла."""
    try:
        doc = DocxDocument(filepath)
    except Exception:
        return []

    entries = []
    current_rubric = ''
    seen_headlines = set()

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        style_name = (para.style.name or '').lower() if para.style else ''

        # Пропускаем записи из оглавления (TOC)
        if 'toc' in style_name:
            continue

        # Пропускаем служебные строки (ДО heading, чтобы не стали рубриками)
        text_lower = text.lower()
        if any(skip in text_lower for skip in _SKIP_PHRASES):
            continue

        # Определяем heading (стиль или жирный текст)
        is_heading = False
        if 'heading' in style_name:
            is_heading = True
        elif len(text) < 200 and para.runs and all(r.bold for r in para.runs if r.text.strip()):
            is_heading = True

        # Heading без источника → рубрика (даже короткие: «ТЭК», «ОПК»)
        if is_heading and len(text) < 200 and not _HEADLINE_SOURCE_RE.search(text):
            current_rubric = re.sub(r'\s+\d+$', '', text).strip()
            continue

        # Короткие не-заголовки пропускаем
        if len(text) < 5:
            continue

        # Главный фильтр: ищем паттерн «(Источник, дата/время)»
        if not _HEADLINE_SOURCE_RE.search(text):
            continue

        # Извлекаем источник
        source_match = re.search(
            r'\(([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+),\s*\d', text
        )
        source = source_match.group(1).strip() if source_match else ''

        # Чистый заголовок (без "(Источник, время)")
        clean_headline = re.sub(
            r'\s*\([А-Яа-яA-Za-z][А-Яа-яA-Za-z0-9 .\-]+,\s*\d[^)]*\)\s*$',
            '', text
        ).strip()

        # Дедупликация внутри файла
        dedup_key = clean_headline.lower()
        if dedup_key in seen_headlines:
            continue
        seen_headlines.add(dedup_key)

        entries.append({
            'headline': text,
            'rubric': current_rubric,
            'source': source,
        })

    return entries
