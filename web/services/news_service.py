"""Доступ к новостной PostgreSQL (таблица texts)."""

import psycopg2
from psycopg2.extras import RealDictCursor

from ..config import DB_CONFIG, SOURCE_MAPPING
from .text_normalize import normalize_caption, normalize_news_text


def get_news_db():
    return psycopg2.connect(**DB_CONFIG)


def fetch_news(start_dt, end_dt, source_ids=None):
    """Новости за период с приведением дат и source_name."""
    conn = get_news_db()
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
            row['caption'] = normalize_caption(row.get('caption'))
            row['text'] = normalize_news_text(row.get('text'))
            row['source_name'] = SOURCE_MAPPING.get(row['source_id'], str(row['source_id']))
            if row['load_date']:
                row['load_date'] = row['load_date'].strftime("%d.%m.%Y %H:%M")
            if row['pub_date']:
                row['pub_date'] = row['pub_date'].strftime("%d.%m.%Y %H:%M")
            row['text_preview'] = (
                (row['text'][:300] + '…') if row['text'] and len(row['text']) > 300 else row['text']
            )
        return rows
    finally:
        conn.close()
