"""
Добавляет/обновляет вручную заданный список Telegram-каналов.

Список ниже — каналы, которых нет в публичном TG Atlas snapshot.
Скрипт идемпотентен: существующие каналы обновляются, новые добавляются.
По умолчанию dry-run, запись только с --apply.

Примеры:
    python scripts/add_tg_channels_manual.py
    python scripts/add_tg_channels_manual.py --apply
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

from flask import Flask

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel

# topic/group — из таксономии 11v2.
CHANNELS = [
    {
        'username': 'MWGrenade', 'name': 'Мизулина с гранатой',
        'description': 'Чужие проблемы — их бизнес. Их проблемы — наша повестка.',
        'subscribers': 10300, 'topic': 'v11_general_news',
    },
    {
        'username': 'agentstvonews', 'name': 'Агентство. Новости',
        'description': 'Новостное агентство.',
        'subscribers': 103658, 'topic': 'v11_general_news',
    },
    {
        'username': 'astrapress', 'name': 'ASTRA',
        'description': 'Независимое издание без цензуры.',
        'subscribers': 350305, 'topic': 'v11_general_news',
    },
    {
        'username': 'criminallru', 'name': 'Компромат ГРУПП',
        'description': 'Новости о преступных схемах, коррупции и силовых структурах.',
        'subscribers': 52092, 'topic': 'v11_incidents',
    },
    {
        'username': 'criminalru', 'name': 'Компромат Групп',
        'description': 'Материалы о преступных схемах в органах власти, политике и спецслужбах.',
        'subscribers': 117128, 'topic': 'v11_incidents',
    },
    {
        'username': 'ejdailyru', 'name': 'ЕЖ',
        'description': 'И Ежу понятно! Новости, ссылки, комментарии.',
        'subscribers': 672390, 'topic': 'v11_general_news',
    },
    {
        'username': 'futlyar_info', 'name': 'Футляр от виолончели',
        'description': 'Никто не забыт, ничто не забыто.',
        'subscribers': 13100, 'topic': 'v11_general_news',
    },
    {
        'username': 'istories_media', 'name': 'Важные истории',
        'description': 'Независимые расследования.',
        'subscribers': 126000, 'topic': 'v11_general_news',
    },
    {
        'username': 'operobzor', 'name': 'Оперативный обзор',
        'description': 'Оперативный обзор.',
        'subscribers': 0, 'topic': 'v11_incidents',
    },
    {
        'username': 'ord_ru', 'name': 'ОРД RU',
        'description': 'Расследования и общественно-политические материалы.',
        'subscribers': 131, 'topic': 'v11_general_news',
    },
    {
        'username': 'politica_kitchen', 'name': 'ПОЛИТКУХНЯ',
        'description': 'Взятки и власть: кто стоит за схемами.',
        'subscribers': 34641, 'topic': 'v11_political_processes',
    },
    {
        'username': 'rucriminalinfo_2', 'name': 'ВЧК-ОГПУ',
        'description': 'Расследования, криминал, коррупция.',
        'subscribers': 220559, 'topic': 'v11_incidents',
    },
]

GROUPS = {
    'v11_general_news': ('v11_news_society', 'Новости и общество'),
    'v11_incidents': ('v11_news_society', 'Новости и общество'),
    'v11_political_processes': ('v11_politics_world', 'Политика и международные отношения'),
}

TOPIC_LABELS = {
    'v11_general_news': 'Общая новостная повестка',
    'v11_incidents': 'Происшествия и безопасность',
    'v11_political_processes': 'Политика и власть',
}


def dump_channels(path):
    columns = [column.name for column in TgChannel.__table__.columns]
    rows = [
        {column: getattr(channel, column) for column in columns}
        for channel in TgChannel.query.all()
    ]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2, default=str)
    return len(rows)


def apply_channel(channel, item):
    topic = item['topic']
    group, group_label = GROUPS[topic]
    channel.username = item['username'].lower()
    channel.name = item['name']
    channel.category = 'news'
    channel.subcategory = topic
    channel.country = 'RU'
    channel.region = ''
    channel.region_hint = ''
    channel.channel_type = 'unknown'
    channel.source = 'manual'
    channel.description = item['description']
    channel.subscribers = item['subscribers']
    channel.is_active = True
    channel.last_meta_at = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    channel.search_text = f"{item['name']} {item['username']} {item['description']}".lower()
    channel.tg_monitor = True
    channel.tg_interval_min = 30
    channel.topic = topic
    channel.topic_label = TOPIC_LABELS[topic]
    channel.topic_group = group
    channel.topic_group_label = group_label
    channel.topic_path = json.dumps([group, topic], ensure_ascii=False)
    channel.topic_suggested = topic
    channel.topic_score = 1.0
    channel.topic_source = 'manual'
    channel.classification_version = 'manual'
    channel.secondary_topics = '[]'
    channel.geography_country = 'RU'
    channel.geography_regions = '[]'
    channel.geography_scope = 'country'
    channel.geography_relevance = 'national'
    channel.topic_review_required = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--backup-dir', default=os.path.join(ROOT, 'backups'))
    args = parser.parse_args()

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()
        existing = {
            (channel.username or '').lower(): channel
            for channel in TgChannel.query.all()
        }
        new = [item for item in CHANNELS if item['username'].lower() not in existing]
        upd = [item for item in CHANNELS if item['username'].lower() in existing]

        print(f'Всего в списке: {len(CHANNELS)}')
        print(f'Новых: {len(new)}')
        print(f'Будут обновлены: {len(upd)}')
        for item in new:
            print(f'  + @{item["username"]} | {item["name"]} | {item["topic"]}')
        for item in upd:
            current = existing[item['username'].lower()]
            print(f'  ~ @{item["username"]} | было: {current.category}/{current.topic} | '
                  f'станет: news/{item["topic"]}')

        if not args.apply:
            print('\nDry-run. Для записи: python scripts/add_tg_channels_manual.py --apply')
            return

        os.makedirs(args.backup_dir, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = os.path.join(args.backup_dir, f'tg_channels_manual_{stamp}.json')
        count = dump_channels(backup_path)
        print(f'\nБэкап tg_channels: {backup_path} ({count} строк)')

        for item in CHANNELS:
            channel = existing.get(item['username'].lower())
            if channel is None:
                channel = TgChannel(username=item['username'].lower())
                db.session.add(channel)
            apply_channel(channel, item)

        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        print(f'Готово. Всего в tg_channels: {TgChannel.query.count()}')
        print('Дальше: python scripts/build_tg_map.py')


if __name__ == '__main__':
    main()
