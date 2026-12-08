"""Индексы быстрого поиска по ленте Telegram (pg_trgm).

Запускать на сервере после миграции состояния:
    python scripts/ensure_tg_search_index.py

Требуется PostgreSQL и права на CREATE EXTENSION (pg_trgm — trusted).
"""

import os
import sys

import psycopg2

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from web.config import DB_CONFIG

INDEXES = [
    ('idx_tg_posts_text_trgm', 'lower(text)'),
    ('idx_tg_posts_title_trgm', 'lower(title)'),
    ('idx_tg_posts_channel_trgm', 'lower(channel_username)'),
]


def main():
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    cur = conn.cursor()
    try:
        cur.execute('create extension if not exists pg_trgm')
        print('pg_trgm: ok')
    except Exception as exc:
        print(f'pg_trgm error: {exc}')
        raise SystemExit(1)

    for name, expression in INDEXES:
        cur.execute(
            f'create index if not exists {name} '
            f'on tg_posts using gin ({expression} gin_trgm_ops)'
        )
        print(f'{name}: ok')

    cur.close()
    conn.close()


if __name__ == '__main__':
    main()
