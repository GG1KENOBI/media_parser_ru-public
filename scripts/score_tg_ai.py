"""Разметка Telegram-постов AI-детектором.

Примеры:
    python scripts/score_tg_ai.py --days 30 --examples 20
    python scripts/score_tg_ai.py --days 30 --limit 1000 --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from web.database import TgPost, db
from web.services import ai_text_service
from web.worker import get_worker_app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--examples', type=int, default=20)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()

    app = get_worker_app()
    cutoff = (datetime.utcnow() - timedelta(days=args.days)).strftime('%Y-%m-%d')
    counts = Counter()
    samples = {'ai': [], 'review': []}
    processed = 0
    changed = 0
    pending_commit = 0

    with app.app_context():
        query = (
            TgPost.query
            .filter(TgPost.posted_at >= cutoff)
            .order_by(TgPost.id.desc())
        )
        if args.limit:
            query = query.limit(args.limit)
        rows = query.all()
        for post in rows:
            if post.ai_label and not args.force:
                counts[post.ai_label] += 1
                continue
            result = ai_text_service.score_text(post.text or post.title or '')
            if result is None:
                counts['skipped'] += 1
                continue
            counts[result['label']] += 1
            processed += 1
            if result['label'] in samples and len(samples[result['label']]) < args.examples:
                samples[result['label']].append({
                    'id': post.id,
                    'channel': post.channel_username or '',
                    'score': result['score'],
                    'text': (post.text or post.title or '')[:300],
                })
            if args.apply:
                post.ai_score = result['score']
                post.ai_label = result['label']
                post.ai_reasons = f"modernbert: {result['score']:.3f}"
                post.ai_checked_at = datetime.utcnow()
                changed += 1
                pending_commit += 1
                if pending_commit >= 200:
                    db.session.commit()
                    pending_commit = 0
        if args.apply and pending_commit:
            db.session.commit()

    output = {
        'days': args.days,
        'rows': len(rows),
        'processed': processed,
        'changed': changed,
        'counts': dict(counts),
        'samples': samples,
    }
    print(json.dumps(output, ensure_ascii=True, indent=1))


if __name__ == '__main__':
    main()
