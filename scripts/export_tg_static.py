"""
Экспорт каталога Telegram в формате оригинального TG Atlas.

Результат полностью совместим со статическим фронтендом tgatlas:
    web/static/tg/data/channels.js
    web/static/tg/data/channels.json

Оригинальный фронтенд сам классифицирует каналы на клиенте
(web/static/tg/topics.js), поэтому в выгрузку отдаются исходные поля:
category, subcategory, region, country, channel_type и т.д.

Использование:
    python scripts/export_tg_static.py
"""

import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from flask import Flask

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel

OUT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', 'web', 'static', 'tg', 'data')
)


def channel_to_row(ch):
    """Поля один-в-один как в src/exporter.py оригинального tgatlas."""
    username = ch.username
    source = ch.source or 'manual'
    return {
        'id': username,
        'telegram_id': ch.telegram_id,
        'username': username,
        'name': ch.name or username,
        'category': ch.category or 'other',
        'subcategory': ch.subcategory,
        'region': ch.region or None,
        'region_hint': ch.region_hint or None,
        'country': ch.country or '',
        'source': source,
        'sources': [source] if source else [],
        'channel_type': ch.channel_type or 'unknown',
        'region_confidence': 0.0,
        'region_source': None,
        'region_reason': None,
        'region_candidates': [],
        'region_review_required': False,
        'description': ch.description or '',
        'subscribers': ch.subscribers or 0,
        'url': f'https://t.me/{username}',
        'last_parsed_at': ch.last_meta_at or None,
        'original_subcategory': ch.subcategory,
    }


def main():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        channels = TgChannel.query.order_by(TgChannel.subscribers.desc()).all()
        if not channels:
            raise SystemExit('Нет каналов в tg_channels — сначала импортируйте дамп')

        rows = [channel_to_row(ch) for ch in channels]
        payload = {
            'generated_at': datetime.now(timezone.utc).isoformat(),
            '_sample': False,
            'channels': rows,
        }

        os.makedirs(OUT_DIR, exist_ok=True)
        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)

        with open(os.path.join(OUT_DIR, 'channels.json'), 'w', encoding='utf-8') as f:
            f.write(payload_json)

        with open(os.path.join(OUT_DIR, 'channels.js'), 'w', encoding='utf-8') as f:
            f.write('window.TG_DATA = ' + payload_json + ';\n')

        print(f'экспортировано каналов: {len(rows)}')
        print(f'  {os.path.join(OUT_DIR, "channels.js")}')
        print(f'  {os.path.join(OUT_DIR, "channels.json")}')


if __name__ == '__main__':
    main()
