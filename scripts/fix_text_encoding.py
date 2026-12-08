"""Разовая чистка кракозябр в PostgreSQL `texts`.

Перед изменением создаёт таблицу-бэкап `texts_encoding_backup` и JSONL-файл
в runtime/backups. По умолчанию работает в режиме проверки (dry-run).

Примеры:
    python scripts/fix_text_encoding.py
    python scripts/fix_text_encoding.py --apply
    python scripts/fix_text_encoding.py --apply --include-text
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import zlib
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import psycopg2
from psycopg2.extras import RealDictCursor

from web.config import BASE_DIR, DB_CONFIG
from web.services.text_normalize import (
    fix_mojibake, normalize_caption, normalize_news_text,
)

MARKERS = r'[–—∏Ω∫ÃÐÑâ€]'


def _ensure_backup_table(cur):
    cur.execute(
        '''
        CREATE TABLE IF NOT EXISTS texts_encoding_backup (
            id bigserial PRIMARY KEY,
            text_id bigint NOT NULL,
            old_caption text,
            new_caption text,
            old_text text,
            new_text text,
            fixed_at timestamp with time zone DEFAULT now()
        )
        '''
    )
    cur.execute(
        'CREATE INDEX IF NOT EXISTS idx_texts_encoding_backup_text_id '
        'ON texts_encoding_backup (text_id)'
    )


def _backup_file():
    directory = Path(BASE_DIR) / 'runtime' / 'backups'
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f'text_encoding_{datetime.now():%Y%m%d_%H%M%S}.jsonl'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true', help='записать изменения')
    parser.add_argument('--include-text', action='store_true', help='чинить и Text, не только caption')
    parser.add_argument('--limit', type=int, default=0, help='ограничить число строк')
    args = parser.parse_args()

    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = False
    cur = conn.cursor(cursor_factory=RealDictCursor)

    where = ['"caption" ~ %s']
    params = [MARKERS]
    if args.include_text:
        where = ['("caption" ~ %s OR "Text" ~ %s)']
        params = [MARKERS, MARKERS]

    sql = (
        'SELECT "ID", "caption", "Text", "sourceid", "LoadDate" '
        'FROM "texts" WHERE ' + ' AND '.join(where) + ' ORDER BY "ID"'
    )
    if args.limit:
        sql += f' LIMIT {int(args.limit)}'
    cur.execute(sql, params)
    rows = cur.fetchall()
    print(f'Найдено строк с маркерами: {len(rows)}')

    changed = []
    for row in rows:
        old_caption = row.get('caption') or ''
        old_text = row.get('Text') or ''
        caption_fixed = fix_mojibake(old_caption) != old_caption
        text_fixed = args.include_text and fix_mojibake(old_text) != old_text
        if not caption_fixed and not text_fixed:
            continue
        new_caption = normalize_caption(old_caption)
        new_text = normalize_news_text(old_text) if args.include_text else old_text
        changed.append((row, old_caption, new_caption, old_text, new_text))

    print(f'Будет исправлено: {len(changed)}')
    for row, old_caption, new_caption, old_text, new_text in changed[:10]:
        print(
            f'  ID {row["ID"]}: {ascii(old_caption[:70])} '
            f'-> {ascii(new_caption[:70])}'
        )

    if not args.apply:
        print('Dry-run. Для записи добавьте --apply')
        conn.close()
        return

    if not changed:
        conn.close()
        return

    backup_path = _backup_file()
    _ensure_backup_table(cur)

    with backup_path.open('w', encoding='utf-8') as backup:
        for index, (row, old_caption, new_caption, old_text, new_text) in enumerate(changed, 1):
            payload = {
                'text_id': row['ID'],
                'old_caption': old_caption,
                'new_caption': new_caption,
                'old_text': old_text,
                'new_text': new_text,
                'sourceid': row.get('sourceid'),
                'load_date': str(row.get('LoadDate') or ''),
            }
            backup.write(json.dumps(payload, ensure_ascii=False) + '\n')
            cur.execute(
                '''
                INSERT INTO texts_encoding_backup
                    (text_id, old_caption, new_caption, old_text, new_text)
                VALUES (%s, %s, %s, %s, %s)
                ''',
                (row['ID'], old_caption, new_caption, old_text, new_text),
            )
            if new_caption != old_caption:
                cur.execute(
                    'UPDATE "texts" SET "caption"=%s, crc1=%s WHERE "ID"=%s',
                    (new_caption, zlib.crc32(new_caption.encode('utf-8')), row['ID']),
                )
            if new_text != old_text:
                cur.execute(
                    'UPDATE "texts" SET "Text"=%s, crc=%s WHERE "ID"=%s',
                    (new_text, zlib.crc32(new_text.encode('utf-8')), row['ID']),
                )
            if index % 200 == 0:
                conn.commit()
                print(f'  обработано {index}/{len(changed)}')
        conn.commit()

    cur.close()
    conn.close()
    print(f'Готово. Бэкап: {backup_path}')


if __name__ == '__main__':
    main()
