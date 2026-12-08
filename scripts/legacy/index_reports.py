#!/usr/bin/env python3
"""
Автономный скрипт индексации DOCX-отчётов в ChromaDB.
Эмбеддинги получаются через curl (subprocess) → Ollama /api/embed.

Использование:
    python index_reports.py /путь/к/папке/со/сводками
    python index_reports.py                              # берёт путь из REPORT_SHARE_PATH

Переменные окружения:
    REPORT_SHARE_PATH   — путь к папке с отчётами
    OLLAMA_EMBED_URL    — URL Ollama embed  (по умолчанию http://192.168.10.113:11434/api/embed)
    OLLAMA_EMBED_MODEL  — модель эмбеддингов (по умолчанию all-minilm)
    OLLAMA_EMBED_DIMENSIONS — размерность эмбеддингов (опционально)
    CHROMA_PERSIST_DIR  — путь к ChromaDB    (по умолчанию web/chroma_db)
    BATCH_SIZE          — размер батча       (по умолчанию 32)
"""

import os
import re
import sys
import json
import time
import subprocess
import traceback

from docx import Document as DocxDocument
import chromadb

# ─── Настройки ──────────────────────────────────────────────────

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

OLLAMA_EMBED_URL = os.environ.get("OLLAMA_EMBED_URL", "http://192.168.10.113:11434/api/embed")
OLLAMA_EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "all-minilm")
OLLAMA_EMBED_DIMENSIONS = os.environ.get("OLLAMA_EMBED_DIMENSIONS")
CHROMA_PERSIST_DIR = os.environ.get("CHROMA_PERSIST_DIR", os.path.join(BASE_DIR, "web", "chroma_db"))
REPORT_SHARE_BASE = os.environ.get("REPORT_SHARE_PATH", r"\\192.168.10.252\Public\!СВОДКИ\CC")
BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "32"))
EMBED_DIMENSIONS = int(OLLAMA_EMBED_DIMENSIONS) if OLLAMA_EMBED_DIMENSIONS else None


def zero_embedding():
    return [0.0] * (EMBED_DIMENSIONS or 384)


# ─── Эмбеддинги через curl ─────────────────────────────────────

def get_embeddings_curl(texts, timeout=300):
    """
    Получает эмбеддинги через curl → Ollama /api/embed.
    texts: list[str], возвращает list[list[float]] или None.
    """
    if not texts:
        return []

    payload_data = {
        "model": OLLAMA_EMBED_MODEL,
        "input": texts,
    }
    if EMBED_DIMENSIONS:
        payload_data["dimensions"] = EMBED_DIMENSIONS
    payload = json.dumps(payload_data)

    try:
        result = subprocess.run(
            [
                "curl", "-s", "-S",
                "--max-time", str(timeout),
                "-X", "POST",
                OLLAMA_EMBED_URL,
                "-H", "Content-Type: application/json",
                "-d", payload,
            ],
            capture_output=True,
            text=True,
            timeout=timeout + 10,
        )

        if result.returncode != 0:
            print(f"  [ОШИБКА] curl вернул код {result.returncode}: {result.stderr.strip()}")
            return None

        data = json.loads(result.stdout)
        embeddings = data.get("embeddings") or data.get("embedding")

        if not embeddings:
            print(f"  [ОШИБКА] Нет эмбеддингов в ответе: {list(data.keys())}")
            return None

        if isinstance(embeddings[0], list):
            globals()['EMBED_DIMENSIONS'] = len(embeddings[0])
            return embeddings
        globals()['EMBED_DIMENSIONS'] = len(embeddings)
        return [embeddings]

    except subprocess.TimeoutExpired:
        print(f"  [ОШИБКА] curl timeout ({timeout}s) для батча из {len(texts)} текстов")
        return None
    except json.JSONDecodeError as e:
        print(f"  [ОШИБКА] Невалидный JSON от Ollama: {e}")
        return None
    except Exception as e:
        print(f"  [ОШИБКА] {e}")
        return None


def test_ollama():
    """Проверяет доступность Ollama."""
    embs = get_embeddings_curl(["тест"], timeout=30)
    if embs and len(embs) == 1 and len(embs[0]) > 0:
        print(f"✓ Ollama доступна. Модель: {OLLAMA_EMBED_MODEL}, размерность: {len(embs[0])}")
        return True
    print("✗ Ollama недоступна или не вернула эмбеддинг")
    return False


# ─── Извлечение заголовков из DOCX ──────────────────────────────

def detect_report_type(filename):
    fname_lower = filename.lower()
    if 'чп' in fname_lower or 'чс' in fname_lower:
        return 'ЧП'
    if 'обзор' in fname_lower or 'сми' in fname_lower:
        return 'Обзор СМИ'
    if 'эконом' in fname_lower:
        return 'Экономика'
    return 'Экономика'


def extract_date_from_path(filepath):
    match = re.search(r'(\d{2}\.\d{2}\.\d{4})', filepath)
    return match.group(1) if match else ''


def extract_headlines_from_docx(filepath):
    try:
        doc = DocxDocument(filepath)
    except Exception:
        return []

    entries = []
    current_rubric = ''

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text or len(text) < 10:
            continue

        is_heading = False
        if para.style and 'heading' in (para.style.name or '').lower():
            is_heading = True
        elif para.runs and all(r.bold for r in para.runs if r.text.strip()):
            is_heading = True

        if is_heading and len(text) < 200:
            current_rubric = text
            continue

        if 20 <= len(text) <= 300:
            if any(skip in text.lower() for skip in [
                'по состоянию на', 'подготовлено', 'утверждаю',
                'оглавление', 'содержание', 'стр.',
            ]):
                continue

            source = ''
            source_match = re.match(r'^([А-Яа-яA-Za-z. ]+)\s*[-–—]\s*', text)
            if source_match and len(source_match.group(1)) < 40:
                source = source_match.group(1).strip()

            entries.append({
                'headline': text,
                'rubric': current_rubric,
                'source': source,
            })

    return entries


# ─── ChromaDB ───────────────────────────────────────────────────

class CurlEmbeddingFunction(chromadb.EmbeddingFunction):
    """Embedding function через curl для ChromaDB (используется при поиске)."""
    def __init__(self):
        pass

    def __call__(self, input):
        results = []
        for i in range(0, len(input), BATCH_SIZE):
            chunk = input[i:i + BATCH_SIZE]
            embs = get_embeddings_curl(chunk, timeout=120)
            if embs and len(embs) == len(chunk):
                results.extend(embs)
            else:
                results.extend([zero_embedding() for _ in chunk])
        return results


def get_collection(use_embeddings=True):
    os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
    client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    embed_fn = CurlEmbeddingFunction() if use_embeddings else None
    return client.get_or_create_collection(
        name="report_headlines",
        embedding_function=embed_fn,
        metadata={"hnsw:space": "cosine"},
    )


def get_indexed_files(collection):
    indexed = set()
    try:
        existing = collection.get(include=['metadatas'])
        if existing and existing['metadatas']:
            for meta in existing['metadatas']:
                if meta and 'file_path' in meta:
                    indexed.add(meta['file_path'])
    except Exception:
        pass
    return indexed


def flush_batch(collection, ids, docs, metas, embeddings=None):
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
        print(f"  [ОШИБКА ChromaDB] {e}")
        traceback.print_exc()


# ─── Основной процесс ──────────────────────────────────────────

def scan_and_index(base_path):
    if not os.path.exists(base_path):
        print(f"✗ Путь не найден: {base_path}")
        return

    use_embeddings = test_ollama()
    collection = get_collection(use_embeddings)
    indexed_files = get_indexed_files(collection)

    print(f"\nУже в индексе: {collection.count()} записей из {len(indexed_files)} файлов")

    # Собираем docx
    print(f"\nСканируем: {base_path}")
    docx_files = []
    for root, dirs, files in os.walk(base_path):
        for fname in files:
            if fname.lower().endswith('.docx') and not fname.startswith('~$'):
                docx_files.append(os.path.join(root, fname))

    total_files = len(docx_files)
    new_files = [f for f in docx_files if f not in indexed_files]
    print(f"Найдено: {total_files} DOCX файлов, из них новых: {len(new_files)}")

    if not new_files:
        print("Все файлы уже проиндексированы.")
        return

    # Буферы для батчей
    batch_ids = []
    batch_docs = []
    batch_metas = []

    total_entries = 0
    total_batches = 0
    total_errors = 0
    completed_files = 0
    completed_entries = 0
    t_start = time.time()

    print(f"\nНачало индексации...\n")

    for file_idx, fpath in enumerate(new_files):
        fname = os.path.basename(fpath)
        report_type = detect_report_type(fname)
        report_date = extract_date_from_path(fpath)

        try:
            entries = extract_headlines_from_docx(fpath)
        except Exception as e:
            print(f"  [ОШИБКА] {fname}: {e}")
            total_errors += 1
            continue

        for entry_idx, entry in enumerate(entries):
            headline = entry['headline']
            doc_id = f"{fpath}::{entry_idx}"

            meta = {
                'headline': headline[:500],
                'rubric': entry.get('rubric', '')[:200],
                'report_type': report_type,
                'report_date': report_date,
                'source_name': entry.get('source', '')[:200],
                'file_path': fpath,
            }

            batch_ids.append(doc_id)
            batch_docs.append(headline)
            batch_metas.append(meta)
            total_entries += 1

            # Flush по BATCH_SIZE
            if len(batch_ids) >= BATCH_SIZE:
                total_batches += 1
                t_batch = time.time()
                _do_flush(collection, batch_ids, batch_docs, batch_metas, use_embeddings)
                batch_time = time.time() - t_batch

                elapsed = time.time() - t_start
                speed = total_entries / elapsed if elapsed > 0 else 0
                eta_text = "ETA калибруется"
                if completed_files >= 5 and completed_entries > 0 and speed > 0:
                    avg_entries_per_file = completed_entries / completed_files
                    est_total_entries = avg_entries_per_file * len(new_files)
                    remaining = max(est_total_entries - total_entries, 0) / speed
                    eta_text = f"~{remaining / 60:.0f} мин осталось"

                print(
                    f"  Батч #{total_batches}: {len(batch_ids)} текстов → "
                    f"{batch_time:.1f}с | "
                    f"Файлов: {file_idx + 1}/{len(new_files)} | "
                    f"Заголовков: {total_entries} | "
                    f"{speed:.1f} записей/с | "
                    f"{eta_text}"
                )

                batch_ids.clear()
                batch_docs.clear()
                batch_metas.clear()

        completed_files += 1
        completed_entries = total_entries

    # Остаток
    if batch_ids:
        _do_flush(collection, batch_ids, batch_docs, batch_metas, use_embeddings)

    elapsed = time.time() - t_start
    total_in_db = collection.count()
    print(f"\n\n{'='*60}")
    print(f"Готово за {elapsed / 60:.1f} мин")
    print(f"  Файлов обработано: {len(new_files)}")
    print(f"  Заголовков добавлено: {total_entries}")
    print(f"  Ошибок: {total_errors}")
    print(f"  Всего в ChromaDB: {total_in_db}")
    print(f"  Эмбеддинги: {'да' if use_embeddings else 'нет (текстовый fallback)'}")


def _do_flush(collection, ids, docs, metas, use_embeddings):
    """Получает эмбеддинги через curl и пишет в ChromaDB."""
    embeds = None
    if use_embeddings:
        embeds = get_embeddings_curl(docs, timeout=300)
        if not embeds or len(embeds) != len(docs):
            # Retry с меньшими кусками
            embeds = []
            mini = max(1, len(docs) // 4)
            for i in range(0, len(docs), mini):
                chunk = docs[i:i + mini]
                e = get_embeddings_curl(chunk, timeout=300)
                if e and len(e) == len(chunk):
                    embeds.extend(e)
                else:
                    embeds.extend([zero_embedding() for _ in chunk])
    flush_batch(collection, ids, docs, metas, embeds)


# ─── Точка входа ────────────────────────────────────────────────

if __name__ == '__main__':
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        path = REPORT_SHARE_BASE

    print(f"{'='*60}")
    print(f"  Индексация DOCX отчётов → ChromaDB")
    print(f"  Ollama:   {OLLAMA_EMBED_URL}")
    print(f"  Модель:   {OLLAMA_EMBED_MODEL}")
    print(f"  ChromaDB: {CHROMA_PERSIST_DIR}")
    print(f"  Батч:     {BATCH_SIZE}")
    print(f"  Путь:     {path}")
    print(f"{'='*60}")

    scan_and_index(path)
