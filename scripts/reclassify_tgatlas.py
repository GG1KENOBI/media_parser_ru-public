"""
Пересчёт тем Telegram-каналов по таксономии TG Atlas V2 (18 групп / 55 тем).

Использование:
    python scripts/reclassify_tgatlas.py

Таксономия лежит в scripts/data/tg_taxonomy.json (из web/taxonomy.js репозитория).
"""

import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from flask import Flask
from sqlalchemy import text

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel

TAXONOMY_PATH = os.path.join(
    os.path.dirname(__file__), '..', 'web', 'data', 'tg_taxonomy.json'
)

AD_RE = re.compile(
    r'(?:по (?:вопросам )?(?:реклам|сотрудничеств)|разместить реклам|'
    r'реклам(?:а|ный отдел)\s*[:👉📩]|для связи\s*[:👉]|обратная связь\s*[:👉]|'
    r'регистраци[яи] в|зарегистрирован|заявление (?:на|ркн)|реестр ркн|'
    r'\bркн\s*[:№]|\bpr\s*:)',
    re.IGNORECASE,
)
URL_RE = re.compile(
    r'https?://\S+|\b(?:t\.me|vk\.com|www\.)\S*|[\w.+-]+@[\w.-]+\.\w+|@\w+',
    re.IGNORECASE,
)


def normalize(value):
    value = unicodedata.normalize('NFKC', str(value or '')).lower().replace('ё', 'е')
    chars = [ch if ch.isalnum() else ' ' for ch in value]
    return re.sub(r'\s+', ' ', ''.join(chars)).strip()


def informative_description(value):
    lines = []
    for line in str(value or '').splitlines():
        line = AD_RE.split(line)[0]
        line = URL_RE.sub(' ', line).strip()
        if line:
            lines.append(line)
    return '\n'.join(lines)


def matches(keyword, text, field):
    pattern = normalize(keyword)
    if ' ' in pattern:
        return f' {pattern} ' in f' {text} '
    ascii_word = bool(re.fullmatch(r'[a-z0-9]+', pattern))
    min_len = 5 if ascii_word else 4
    for token in text.split(' '):
        if keyword == 'авто' and any(
            token.startswith(x) for x in ('автомат', 'автор', 'автоном', 'автопортрет')
        ):
            continue
        if keyword == 'искусств' and token.startswith('искусствен'):
            continue
        if keyword == 'новост' and token.startswith('новостро'):
            continue
        if token == pattern:
            return True
        if len(pattern) >= min_len and token.startswith(pattern):
            return True
        if (
            field == 'username'
            and len(pattern) >= 5
            and ascii_word
            and token.endswith(pattern)
            and not (pattern == 'sport' and re.search(r'(?:transport|passport)$', token))
        ):
            return True
    return False


class Classifier:
    def __init__(self, taxonomy):
        self.taxonomy = taxonomy
        self.topics = taxonomy['topics']
        self.by_id = {t['id']: t for t in self.topics}
        self.groups = {g['id']: g for g in taxonomy['groups']}

    def classify(self, name='', username='', description='', threshold=3):
        fields = [
            ('name', normalize(name), 4),
            ('username', normalize(username), 3),
            ('description', normalize(informative_description(description)), 2),
        ]
        ranked = []
        strong_description = set()

        for topic in self.topics:
            score = 0
            evidence = []
            for field, value, weight in fields:
                found = [k for k in topic.get('keywords', []) if matches(k, value, field)]
                if found:
                    score += weight * min(len(found), 3)
                    evidence.extend(f'{field}:{k}' for k in found[:3])
            if any(
                matches(k, fields[2][1], 'description')
                for k in topic.get('strong_description_keywords', [])
            ):
                strong_description.add(topic['id'])
            if topic['id'] == 'general':
                score *= 0.5
            if score:
                ranked.append({'id': topic['id'], 'score': score, 'evidence': evidence})

        ranked.sort(key=lambda r: (-r['score'], r['id']))

        qualified = [
            r for r in ranked
            if r['score'] >= (
                min(threshold, 2)
                if r['id'] == 'general' or r['id'] in strong_description
                else threshold
            )
        ]
        qualified = [
            r for r in qualified
            if not any(
                r['id'] in self.by_id[c['id']].get('refines', [])
                for c in qualified
            )
        ]

        best = qualified[0] if qualified else (ranked[0] if ranked else {'id': 'other', 'score': 0})
        winner = best['id'] if qualified else 'other'

        ambiguous = (
            len(qualified) > 1
            and qualified[1]['id'] != 'general'
            and best['score'] - qualified[1]['score'] < 2
        )
        tags = [
            r['id'] for r in qualified
            if r['id'] not in (winner, 'general') and r['score'] >= max(3, best['score'] * 0.6)
        ][:3]

        return {
            'topic': winner,
            'score': best['score'],
            'tags': tags,
            'ambiguous': ambiguous,
        }

    def group_of(self, topic_id):
        topic = self.by_id.get(topic_id)
        if topic is None:
            return 'other_group', 'Тема не уточнена'
        group_id = topic.get('group', 'other_group')
        group = self.groups.get(group_id)
        return group_id, (group or {}).get('label', group_id)

    def label_of(self, topic_id):
        return self.by_id.get(topic_id, {}).get('label', topic_id)


def ensure_columns():
    existing = {
        row[1]
        for row in db.session.execute(text('PRAGMA table_info(tg_channels)')).fetchall()
    }
    for column in ('topic', 'topic_label', 'topic_group', 'topic_group_label'):
        if column not in existing:
            db.session.execute(text(f'ALTER TABLE tg_channels ADD COLUMN {column} TEXT'))
            print(f'добавлена колонка {column}')
    db.session.commit()


def main():
    taxonomy = json.load(open(TAXONOMY_PATH, encoding='utf-8'))
    if str(taxonomy.get('version', '')).startswith('11') or taxonomy.get('source') == 'tgatlas':
        raise SystemExit(
            'Таксономия 11v2 импортируется из снимка TG Atlas, а не эвристикой.\n'
            'Используйте: python scripts/import_tgatlas_11v2.py --apply'
        )
    classifier = Classifier(taxonomy)
    print(f"таксономия v{taxonomy.get('version')}: "
          f"{len(taxonomy['groups'])} групп, {len(taxonomy['topics'])} тем")

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()
        ensure_columns()

        channels = TgChannel.query.all()
        print('каналов:', len(channels))

        from collections import Counter
        by_group = Counter()
        by_topic = Counter()

        declared_map = {
            'business': 'business',
            'crypto': 'crypto',
            'military': 'military',
            'science': 'science',
            'sport': 'sport',
            'tech': 'tech',
        }

        for channel in channels:
            result = classifier.classify(
                channel.name or '', channel.username, channel.description or '',
            )
            topic_id = result['topic']
            declared = declared_map.get((channel.subcategory or '').lower())
            # Если эвристика не уверена, используем старую явную подрубрику
            if topic_id in ('other', 'general') and declared:
                topic_id = declared
            elif topic_id == 'other':
                topic_id = 'general'

            group_id, group_label = classifier.group_of(topic_id)
            channel.topic = topic_id
            channel.topic_label = classifier.label_of(topic_id)
            channel.topic_group = group_id
            channel.topic_group_label = group_label
            by_group[group_label] += 1
            by_topic[channel.topic_label] += 1

        db.session.commit()

        print('\nпо группам:')
        for name, count in by_group.most_common():
            print(f'  {count:4}  {name}')
        print('\nтоп тем:')
        for name, count in by_topic.most_common(15):
            print(f'  {count:4}  {name}')


if __name__ == '__main__':
    main()
