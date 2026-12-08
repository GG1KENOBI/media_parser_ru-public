"""
Обновляет 11v2-разметку у уже существующих каналов по публичному TG Atlas snapshot.

Нужен, когда в БД лежат старые topic/topic_group (например, general/society),
а snapshot уже содержит v11_* поля. Скрипт трогает только разметку:
topic, topic_label, topic_group, topic_group_label, topic_path,
topic_suggested, topic_score, topic_source, classification_version,
secondary_topics, geography_*, topic_review_required.

По умолчанию — dry-run. Запись только с --apply.

Примеры:
    python scripts/update_tgatlas_labels.py
    python scripts/update_tgatlas_labels.py --apply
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

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel
from scripts.import_tgatlas_11v2 import (
    DEFAULT_SNAPSHOT_DIR,
    DEFAULT_TAXONOMY_JS,
    build_taxonomy,
    channel_payload,
    load_taxonomy,
)

LABEL_FIELDS = [
    'topic',
    'topic_label',
    'topic_group',
    'topic_group_label',
    'topic_path',
    'topic_suggested',
    'topic_score',
    'topic_source',
    'classification_version',
    'secondary_topics',
    'geography_country',
    'geography_regions',
    'geography_scope',
    'geography_relevance',
    'topic_review_required',
]


def dump_channels(path):
    columns = [column.name for column in TgChannel.__table__.columns]
    rows = []
    for channel in TgChannel.query.all():
        rows.append({column: getattr(channel, column) for column in columns})
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2, default=str)
    return len(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--snapshot-dir', default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument('--taxonomy', default=DEFAULT_TAXONOMY_JS)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--backup-dir', default=os.path.join(ROOT, 'backups'))
    args = parser.parse_args()

    channels_path = os.path.join(args.snapshot_dir, 'channels.json')
    with open(channels_path, encoding='utf-8') as f:
        snapshot = json.load(f)
    news = {
        row['username'].lower(): row
        for row in snapshot.get('channels', [])
        if row.get('category') == 'news' and row.get('username')
    }

    taxonomy = build_taxonomy(load_taxonomy(args.taxonomy))
    taxonomy_topics = {topic['id']: topic['label'] for topic in taxonomy['topics']}

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        channels = TgChannel.query.filter_by(category='news').all()
        updates = []
        changed = 0
        samples = []

        for channel in channels:
            row = news.get((channel.username or '').lower())
            if not row:
                continue
            payload = channel_payload(row, taxonomy_topics)
            payload['topic_review_required'] = bool(payload.get('topic_review_required'))
            diff = {
                field: payload[field]
                for field in LABEL_FIELDS
                if getattr(channel, field, None) != payload[field]
            }
            if not diff:
                continue
            changed += 1
            if len(samples) < 8:
                samples.append(
                    (
                        channel.username,
                        getattr(channel, 'topic', None),
                        payload.get('topic'),
                        getattr(channel, 'topic_group', None),
                        payload.get('topic_group'),
                    )
                )
            update = {'id': channel.id}
            update.update(payload)
            updates.append(update)

        if args.limit:
            updates = updates[:args.limit]
            changed = len(updates)

        print(f'news в БД: {len(channels)}')
        print(f'news в snapshot: {len(news)}')
        print(f'требуют обновления: {changed}')
        for sample in samples:
            print('  ', sample)

        if not args.apply:
            print('\nDry-run. Для записи: python scripts/update_tgatlas_labels.py --apply')
            return

        if not updates:
            print('Нечего обновлять.')
            return

        os.makedirs(args.backup_dir, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = os.path.join(args.backup_dir, f'tg_channels_labels_{stamp}.json')
        count = dump_channels(backup_path)
        print(f'\nБэкап tg_channels: {backup_path} ({count} строк)')

        try:
            db.session.bulk_update_mappings(TgChannel, updates)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        print(f'Обновлено: {len(updates)}')
        print('Готово. Дальше: python scripts/build_tg_map.py')


if __name__ == '__main__':
    main()
