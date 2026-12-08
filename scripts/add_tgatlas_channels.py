"""
Добавляет в state-БД каналы из публичного TG Atlas snapshot, которых там ещё нет.

По умолчанию — dry-run. Запись в БД только с --apply.

Что делает:
  - читает web/static/tg/snapshot/channels.json (3463 канала: 779 news + 2684 other);
  - сравнивает по username с tg_channels;
  - для отсутствующих собирает topic/geo-разметку через channel_payload()
    из scripts/import_tgatlas_11v2.py;
  - новые other-каналы добавляет с tg_monitor=False, чтобы синк не пошёл
    по 2684 каналам сразу;
  - перед записью сохраняет дамп tg_channels и web/data/tg_map.json в backups/.

Примеры:
    python scripts/add_tgatlas_channels.py                 # dry-run
    python scripts/add_tgatlas_channels.py --limit 5       # dry-run на 5
    python scripts/add_tgatlas_channels.py --apply         # записать всё
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

from flask import Flask
from sqlalchemy import inspect, text

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel
from scripts.import_tgatlas_11v2 import (
    DEFAULT_SNAPSHOT_DIR,
    DEFAULT_TAXONOMY_JS,
    build_taxonomy,
    channel_payload,
    load_taxonomy,
)

COLUMNS = {
    'topic_path': 'TEXT',
    'topic_suggested': 'TEXT',
    'topic_score': 'REAL',
    'topic_source': 'TEXT',
    'classification_version': 'TEXT',
    'secondary_topics': 'TEXT',
    'geography_country': 'TEXT',
    'geography_regions': 'TEXT',
    'geography_scope': 'TEXT',
    'geography_relevance': 'TEXT',
    'topic_review_required': 'BOOLEAN',
}


def clipped(value, limit):
    if value is None:
        return ''
    return str(value)[:limit]


def ensure_columns():
    existing = {column['name'] for column in inspect(db.engine).get_columns('tg_channels')}
    added = []
    for column, sql_type in COLUMNS.items():
        if column in existing:
            continue
        db.session.execute(text(f'ALTER TABLE tg_channels ADD COLUMN {column} {sql_type}'))
        added.append(column)
    if added:
        db.session.commit()
    return added


def dump_channels(path):
    columns = [column.name for column in TgChannel.__table__.columns]
    rows = []
    for channel in TgChannel.query.all():
        rows.append({column: getattr(channel, column) for column in columns})
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2, default=str)
    return len(rows)


def build_mapping(row, taxonomy_topics, monitor_news=False):
    payload = channel_payload(row, taxonomy_topics)
    name = clipped(row.get('name') or row.get('username'), 300)
    username = clipped(row.get('username'), 200)
    description = row.get('description') or ''
    return {
        'username': username,
        'name': name,
        'category': clipped(row.get('category') or 'other', 100),
        'subcategory': clipped(
            row.get('original_subcategory')
            or row.get('subcategory')
            or row.get('primary_category')
            or 'other',
            100,
        ),
        'country': clipped(row.get('country'), 20),
        'region': clipped(row.get('region'), 200),
        'region_hint': clipped(row.get('region_hint'), 200),
        'channel_type': clipped(row.get('channel_type'), 30),
        'source': 'tgatlas-public',
        'description': description,
        'subscribers': int(row.get('subscribers') or 0),
        'is_active': True,
        'last_meta_at': clipped(row.get('last_meta_at'), 40),
        'search_text': f'{name} {username} {description}'.lower(),
        'tg_monitor': bool(monitor_news and row.get('category') == 'news'),
        'tg_interval_min': 30,
        **payload,
        'topic_review_required': bool(payload.get('topic_review_required')),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--snapshot-dir', default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument('--taxonomy', default=DEFAULT_TAXONOMY_JS)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--monitor-news', action='store_true')
    parser.add_argument('--backup-dir', default=os.path.join(ROOT, 'backups'))
    args = parser.parse_args()

    channels_path = os.path.join(args.snapshot_dir, 'channels.json')
    if not os.path.exists(channels_path):
        raise SystemExit(f'Нет snapshot: {channels_path}')
    if not os.path.exists(args.taxonomy):
        raise SystemExit(f'Нет таксономии: {args.taxonomy}')

    taxonomy = build_taxonomy(load_taxonomy(args.taxonomy))
    taxonomy_topics = {topic['id']: topic['label'] for topic in taxonomy['topics']}

    with open(channels_path, encoding='utf-8') as f:
        snapshot = json.load(f)
    rows = [
        row for row in snapshot.get('channels', [])
        if row.get('username') and row.get('category') in ('news', 'other')
    ]
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()
        existing = {
            (channel.username or '').lower()
            for channel in TgChannel.query.with_entities(TgChannel.username).all()
            if channel.username
        }
        missing = [row for row in rows if row['username'].lower() not in existing]
        if args.limit:
            missing = missing[:args.limit]

        print(f'Snapshot: {len(rows)} каналов (news={sum(1 for r in rows if r.get("category") == "news")}, '
              f'other={sum(1 for r in rows if r.get("category") == "other")})')
        print(f'В БД уже есть: {len(existing)}')
        print(f'Не хватает: {len(missing)}')
        print(f'  news: {sum(1 for r in missing if r.get("category") == "news")}')
        print(f'  other: {sum(1 for r in missing if r.get("category") == "other")}')

        groups = {}
        for row in missing:
            group = row.get('topic_group_label') or row.get('topic_group') or 'без группы'
            groups[group] = groups.get(group, 0) + 1
        print('\nПо группам:')
        for label, count in sorted(groups.items(), key=lambda item: -item[1])[:20]:
            print(f'  {count:5}  {label}')

        print('\nПримеры:')
        for row in missing[:10]:
            print(f'  {row.get("username")} | {row.get("name")} | {row.get("category")} | '
                  f'{row.get("topic_group_label") or row.get("topic_group") or ""}')

        if not args.apply:
            print('\nDry-run. Для записи: python scripts/add_tgatlas_channels.py --apply')
            return

        added_columns = ensure_columns()
        if added_columns:
            print(f'Добавлены колонки: {", ".join(added_columns)}')

        os.makedirs(args.backup_dir, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = os.path.join(args.backup_dir, f'tg_channels_{stamp}.json')
        count = dump_channels(backup_path)
        print(f'\nБэкап tg_channels: {backup_path} ({count} строк)')

        map_path = os.path.join(ROOT, 'web', 'data', 'tg_map.json')
        if os.path.exists(map_path):
            map_backup = os.path.join(args.backup_dir, f'tg_map_{stamp}.json')
            shutil.copy2(map_path, map_backup)
            print(f'Бэкап карты: {map_backup}')

        mappings = [build_mapping(row, taxonomy_topics, args.monitor_news) for row in missing]
        if not mappings:
            print('Нечего добавлять.')
            return

        try:
            db.session.bulk_insert_mappings(TgChannel, mappings)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        total = TgChannel.query.count()
        print(f'\nДобавлено: {len(mappings)}')
        print(f'Всего в tg_channels: {total}')
        print('Готово. Дальше: python scripts/build_tg_map.py')


if __name__ == '__main__':
    main()
