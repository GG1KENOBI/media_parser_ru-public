"""
Импорт дампа TG Atlas (PostgreSQL custom dump) в локальную SQLite GeNA.

Использование:
    python scripts/import_tgatlas.py "C:\\path\\atlas-backup.dump"

Требует pgdumplib (pip install pgdumplib).
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pgdumplib
from flask import Flask

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel, TgPost


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def as_str(value):
    if value is None:
        return None
    return str(value)


def main(dump_path):
    if not os.path.exists(dump_path):
        raise SystemExit(f'Дамп не найден: {dump_path}')

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    dump = pgdumplib.load(dump_path)
    channels = list(dump.table_data('public', 'channels'))
    posts = list(dump.table_data('public', 'posts'))

    print(f'в дампе: каналов {len(channels)}, постов {len(posts)}')

    with app.app_context():
        db.create_all()

        # Полный импорт: чистим предыдущие данные
        db.session.query(TgPost).delete()
        db.session.query(TgChannel).delete()
        db.session.commit()

        channel_rows = []
        usernames = {}
        for r in channels:
            # физический порядок колонок в дампе
            username = as_str(r[1])
            if not username:
                continue
            usernames[int(r[0])] = username
            name = as_str(r[2]) or ''
            description = as_str(r[9]) or ''
            channel_rows.append({
                'id': as_int(r[0]),
                'username': username,
                'name': name,
                'category': as_str(r[3]),
                'country': as_str(r[4]),
                'is_active': as_str(r[5]) == 't',
                'last_meta_at': as_str(r[7]),
                'description': description,
                'subscribers': as_int(r[10]),
                'subcategory': as_str(r[12]),
                'region': as_str(r[13]),
                'source': as_str(r[14]),
                'channel_type': as_str(r[15]),
                'region_hint': as_str(r[19]),
                'telegram_id': as_int(r[22]),
                'search_text': f"{name} {username} {description}".lower(),
            })

        db.session.bulk_insert_mappings(TgChannel, channel_rows)
        print(f'каналов импортировано: {len(channel_rows)}')

        post_rows = []
        for p in posts:
            channel_id = as_int(p[1])
            post_rows.append({
                'id': as_int(p[0]),
                'channel_id': channel_id,
                'channel_username': usernames.get(channel_id),
                'tg_message_id': as_int(p[2]),
                'url': as_str(p[3]),
                'text': as_str(p[4]),
                'title': as_str(p[5]),
                'posted_at': as_str(p[6]),
                'views': as_int(p[7]),
            })

        db.session.bulk_insert_mappings(TgPost, post_rows)
        db.session.commit()
        print(f'постов импортировано: {len(post_rows)}')
        print('готово')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit('Укажите путь к дампу: python scripts/import_tgatlas.py <dump>')
    main(sys.argv[1])
