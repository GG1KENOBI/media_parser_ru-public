"""
Импорт разметки TG Atlas 11v2 в курируемый каталог GeNA.

Источник — публичный снимок TG Atlas 0.8.1:
    web/static/tg/snapshot/channels.json
    web/static/tg/classification-v11-taxonomy.js

Скрипт обновляет темy/группу/географию у каналов из `tg_channels` по username.
Ничего не удаляет и не создаёт: каналы, которых нет в снимке, остаются как были.

Использование:
    python scripts/import_tgatlas_11v2.py            # dry-run, только отчёт
    python scripts/import_tgatlas_11v2.py --apply    # записать в БД и таксономию
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from flask import Flask
from sqlalchemy import text

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DEFAULT_SNAPSHOT_DIR = os.path.join(ROOT, 'web', 'static', 'tg', 'snapshot')
DEFAULT_TAXONOMY_JS = os.path.join(
    ROOT, 'web', 'static', 'tg', 'classification-v11-taxonomy.js'
)
OUT_TAXONOMY_PATH = os.path.join(ROOT, 'web', 'data', 'tg_taxonomy.json')

OTHER_GROUP = {'id': 'other_group', 'label': 'Тема не уточнена', 'color': '#83968c'}
OTHER_TOPIC = {
    'id': 'other',
    'label': 'Тема не уточнена',
    'group': 'other_group',
    'color': '#83968c',
}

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
    'topic_review_required': 'INTEGER',
}


def json_dumps(value):
    return json.dumps(value, ensure_ascii=False)


def load_taxonomy(path):
    """Достаёт window.TG_CLASSIFICATION_V11 = {...}; из JS-файла снимка."""
    with open(path, encoding='utf-8') as f:
        raw = f.read()
    marker = 'window.TG_CLASSIFICATION_V11'
    index = raw.find(marker)
    if index < 0:
        raise SystemExit(f'Не найден {marker} в {path}')
    body = raw[raw.find('{', index):]
    return json.loads(body.rstrip().rstrip(';'))


def build_taxonomy(source):
    groups = [
        {
            'id': group['id'],
            'label': group['label'],
            'color': group.get('color', '#83968c'),
        }
        for group in source.get('groups', [])
    ]
    if not any(group['id'] == OTHER_GROUP['id'] for group in groups):
        groups.append(dict(OTHER_GROUP))

    topics = [
        {
            'id': topic['id'],
            'label': topic['label'],
            'group': topic.get('group', ''),
            'color': topic.get('color', '#83968c'),
            'definition': topic.get('definition', ''),
        }
        for topic in source.get('topics', [])
    ]
    if not any(topic['id'] == OTHER_TOPIC['id'] for topic in topics):
        topics.append(dict(OTHER_TOPIC))

    return {
        'version': '11v2',
        'source': 'tgatlas',
        'source_version': source.get('source_version'),
        'fingerprint': source.get('fingerprint'),
        'groups': groups,
        'topics': topics,
    }


def ensure_columns():
    existing = {
        row[1]
        for row in db.session.execute(text('PRAGMA table_info(tg_channels)')).fetchall()
    }
    added = []
    for column, sql_type in COLUMNS.items():
        if column not in existing:
            db.session.execute(
                text(f'ALTER TABLE tg_channels ADD COLUMN {column} {sql_type}')
            )
            added.append(column)
    db.session.commit()
    return added


def channel_payload(row, taxonomy_topics):
    primary = row.get('primary_category') or 'other'
    topic = primary if primary in taxonomy_topics else 'other'
    topic_label = taxonomy_topics.get(topic, OTHER_TOPIC['label'])
    return {
        'topic': topic,
        'topic_label': topic_label,
        'topic_group': row.get('topic_group') or OTHER_GROUP['id'],
        'topic_group_label': row.get('topic_group_label') or OTHER_GROUP['label'],
        'topic_path': json_dumps(row.get('topic_path') or []),
        'topic_suggested': row.get('topic_suggested') or '',
        'topic_score': row.get('topic_score'),
        'topic_source': row.get('topic_source') or '',
        'classification_version': row.get('classification_version') or '',
        'secondary_topics': json_dumps(row.get('secondary_topics') or []),
        'geography_country': row.get('geography_country') or '',
        'geography_regions': json_dumps(row.get('geography_regions') or []),
        'geography_scope': row.get('geography_scope') or '',
        'geography_relevance': row.get('geography_relevance') or '',
        'topic_review_required': int(bool(row.get('topic_review_required'))),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--snapshot-dir', default=DEFAULT_SNAPSHOT_DIR)
    parser.add_argument('--taxonomy', default=DEFAULT_TAXONOMY_JS)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()

    channels_path = os.path.join(args.snapshot_dir, 'channels.json')
    if not os.path.exists(channels_path):
        raise SystemExit(f'Не найден снимок: {channels_path}')
    if not os.path.exists(args.taxonomy):
        raise SystemExit(f'Не найдена таксономия: {args.taxonomy}')

    taxonomy_source = load_taxonomy(args.taxonomy)
    taxonomy = build_taxonomy(taxonomy_source)
    taxonomy_topics = {topic['id']: topic['label'] for topic in taxonomy['topics']}

    with open(channels_path, encoding='utf-8') as f:
        snapshot = json.load(f)

    rows = [row for row in snapshot.get('channels', []) if row.get('category') == 'news']
    if args.limit:
        rows = rows[:args.limit]
    by_username = {row['username'].lower(): row for row in rows if row.get('username')}

    meta = snapshot.get('_snapshot') or {}
    print(f"снимок: {meta.get('reference_at') or '?'} · news-каналов: {len(rows)}")
    print(f"таксономия: {taxonomy.get('source_version')} "
          f"({len(taxonomy['groups'])} групп, {len(taxonomy['topics'])} тем)")

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()
        if args.apply:
            added = ensure_columns()
            if added:
                print('добавлены колонки:', ', '.join(added))

        channels = TgChannel.query.all()
        print(f'каналов в GeNA: {len(channels)}')

        matched = 0
        changed = 0
        missing_snapshot = 0
        group_counts = {}
        topic_counts = {}
        granularity = {}

        for channel in channels:
            row = by_username.get((channel.username or '').lower())
            if not row:
                missing_snapshot += 1
                continue
            matched += 1
            payload = channel_payload(row, taxonomy_topics)
            granularity[row.get('topic_granularity') or 'unknown'] = (
                granularity.get(row.get('topic_granularity') or 'unknown', 0) + 1
            )

            previous = (channel.topic_group, channel.topic, channel.topic_label)
            if args.apply:
                for field, value in payload.items():
                    setattr(channel, field, value)
            new = (payload['topic_group'], payload['topic'], payload['topic_label'])
            if previous != new:
                changed += 1

            group_counts[payload['topic_group_label']] = (
                group_counts.get(payload['topic_group_label'], 0) + 1
            )
            topic_counts[payload['topic_label']] = (
                topic_counts.get(payload['topic_label'], 0) + 1
            )

        print(f'сопоставлено по username: {matched}')
        if missing_snapshot:
            print(f'нет в снимке (оставлены без изменений): {missing_snapshot}')
        print(f'изменится групп/тем: {changed}')

        print('\nпо группам (после импорта):')
        for label, count in sorted(group_counts.items(), key=lambda kv: -kv[1]):
            print(f'  {count:4}  {label}')

        print('\nтемы (топ-15):')
        for label, count in sorted(topic_counts.items(), key=lambda kv: -kv[1])[:15]:
            print(f'  {count:4}  {label}')

        print('\nгранулярность:')
        for name, count in sorted(granularity.items(), key=lambda kv: -kv[1]):
            print(f'  {count:4}  {name}')

        if not args.apply:
            print('\nDry-run. Для записи: python scripts/import_tgatlas_11v2.py --apply')
            return

        db.session.commit()
        with open(OUT_TAXONOMY_PATH, 'w', encoding='utf-8') as f:
            json.dump(taxonomy, f, ensure_ascii=False, indent=2)
        print(f'\nсохранено: {OUT_TAXONOMY_PATH}')
        print('Готово. Пересоберите карту: python scripts/build_tg_map.py')


if __name__ == '__main__':
    main()
