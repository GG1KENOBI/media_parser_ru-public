"""
Предрасчёт раскладок карты Telegram:
  - topics   — t-SNE по меткам 11v2 (группа + тема + описание) и облака подтем;
  - regions  — регионы на силуэте России (сохранённая раскладка, свежие метки);
  - semantic — TF-IDF → SVD → t-SNE + KMeans-кластеры с подписями.

Результат: web/data/tg_map.json (читается API без вычислений на лету).

Использование:
    python scripts/build_tg_map.py
"""

import json
import math
import os
import re
import sys
import time
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from flask import Flask

from web.config import SQLALCHEMY_DATABASE_URI
from web.database import db, TgChannel

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT_PATH = os.path.join(ROOT, 'web', 'data', 'tg_map.json')
ORIGINAL_LAYOUT_PATH = os.path.join(ROOT, 'web', 'data', 'tg_original_layout.json')

GENERAL_GROUPS = {'v11_news_society', 'other_group'}

# Цвета групп TG Atlas 11v2 (совпадают с публичным атласом).
GROUP_COLORS = {
    'v11_news_society': '#8aafa3',
    'v11_politics_world': '#df9cba',
    'v11_economy': '#b2b77c',
    'v11_finance': '#d2b17d',
    'v11_crypto': '#ae91d4',
    'v11_business_work': '#d79d78',
    'v11_technology': '#79aeca',
    'v11_industry_transport': '#b5a58a',
    'v11_science_education': '#8dbab3',
    'v11_culture': '#b399c8',
    'v11_games_entertainment': '#d5a5be',
    'v11_sport': '#98b974',
    'v11_health': '#bc9da9',
    'v11_travel': '#80b5ba',
    'v11_home_hobbies': '#9fb27e',
    'v11_beauty_style': '#c29eb5',
    'v11_family_life': '#c9ab91',
    'v11_law_support': '#96a9c8',
    'other_group': '#83968c',
}

AD_RE = re.compile(
    r'(?:по (?:вопросам )?(?:реклам|сотрудничеств)|разместить реклам|купить реклам|'
    r'реклам(?:а|у|ный отдел)\s*[:👉📩]|для связи\s*[:👉]|обратная связь\s*[:👉]|'
    r'регистраци[яи] в|зарегистрирован|заявление (?:на|ркн)|реестр ркн|'
    r'gosuslugi|snet|ркн|подписаться|t\.me|'
    r'\bpr\s*:)',
    re.IGNORECASE,
)

STOP_WORDS = [
    'https', 'http', 'www', 'ru', 'com', 't', 'me', 'telegram', 'телеграм',
    'канал', 'канала', 'канале', 'новости', 'новостей', 'новость', 'свежие',
    'последние', 'последних', 'главные', 'лучший', 'источник', 'ссылка',
    'ссылке', 'реклама', 'рекламу', 'сотрудничество', 'связи', 'предложениям',
    'жалобам', 'сми', 'медиа', 'онлайн', 'подписаться', 'кратко',
]


def json_list(value):
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def informative_description(value):
    lines = []
    for line in str(value or '').splitlines():
        line = AD_RE.split(line)[0]
        line = re.sub(r'https?://\S+|\b(?:t\.me)\S*|[\w.+-]+@[\w.-]+\.\w+|@\w+', ' ', line, flags=re.I)
        line = line.strip()
        if line:
            lines.append(line)
    return '\n'.join(lines)


def group_color(group):
    return GROUP_COLORS.get(group or '', '#8b8f98')


def node_payload(c, x, y):
    return {
        'username': c.username,
        'name': c.name or c.username,
        'subscribers': c.subscribers or 0,
        'subcategory': c.subcategory or 'другое',
        'topic': c.topic or 'other',
        'topic_label': c.topic_label or 'Тема не уточнена',
        'topic_group': c.topic_group or 'other_group',
        'topic_group_label': c.topic_group_label or 'Тема не уточнена',
        'topic_path': json_list(c.topic_path),
        'classification_version': c.classification_version or '',
        'region': c.region or '',
        'channel_type': c.channel_type or '',
        'x': round(x, 1),
        'y': round(y, 1),
    }


def build_topics(channels):
    """t-SNE по меткам 11v2: группа + тема + описание.

    Официальная раскладка снимка TG Atlas считается по всем 3463 каналам,
    поэтому на подмножестве из 779 точек темы рассыпаются. Для курируемой
    карты считаем свою t-SNE, но с теми же метками и палитрой 11v2.
    """
    if len(channels) < 30:
        return build_topics_ring(channels)
    try:
        return build_topics_tsne(channels)
    except Exception as exc:  # noqa: BLE001 - карта не должна падать из-за ML
        print(f'  t-SNE не удалась ({exc}); использую ring fallback')
        return build_topics_ring(channels)


def build_topics_tsne(channels):
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.manifold import TSNE

    docs = [
        ' '.join([
            channel.topic_group_label or '',
            channel.topic_label or '',
            channel.topic_group_label or '',
            channel.topic_label or '',
            channel.name or '',
            channel.username or '',
            informative_description(channel.description),
        ]).strip()
        for channel in channels
    ]

    vectorizer = TfidfVectorizer(
        max_features=8000,
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
        stop_words=STOP_WORDS,
    )
    matrix = vectorizer.fit_transform(docs)

    n_components = min(50, max(2, min(matrix.shape) - 1))
    reduced = TruncatedSVD(n_components=n_components, random_state=42).fit_transform(matrix)

    perplexity = max(5, min(30, len(channels) // 20))
    points = TSNE(
        n_components=2,
        perplexity=perplexity,
        init='pca',
        learning_rate='auto',
        random_state=42,
    ).fit_transform(reduced)

    xs = points[:, 0]
    ys = points[:, 1]
    span = max(float(xs.max() - xs.min()), float(ys.max() - ys.min())) or 1.0
    scale = 1800.0 / span
    center_x = (float(xs.max()) + float(xs.min())) / 2
    center_y = (float(ys.max()) + float(ys.min())) / 2

    nodes = []
    by_group = {}
    by_neighbourhood = {}
    for index, channel in enumerate(channels):
        group = channel.topic_group or 'other_group'
        payload = node_payload(
            channel,
            (float(xs[index]) - center_x) * scale,
            (float(ys[index]) - center_y) * scale,
        )
        neighbourhood = f'{group}:{channel.topic or "other"}'
        payload.update({
            'cluster': f'group:{group}',
            'neighbourhood': neighbourhood,
            'color': group_color(group),
        })
        nodes.append(payload)
        by_group.setdefault(group, []).append(payload)
        by_neighbourhood.setdefault(neighbourhood, []).append(payload)

    clusters = []
    for group, items in sorted(by_group.items(), key=lambda kv: -len(kv[1])):
        label = next(
            (item['topic_group_label'] for item in items if item['topic_group_label']),
            group,
        )
        group_xs = [item['x'] for item in items]
        group_ys = [item['y'] for item in items]
        cx = sum(group_xs) / len(items)
        cy = sum(group_ys) / len(items)
        pad = 18
        clusters.append({
            'id': f'group:{group}',
            'label': label,
            'color': group_color(group),
            'count': len(items),
            'x': round(min(group_xs) - pad, 1),
            'y': round(min(group_ys) - pad, 1),
            'width': round(max(group_xs) - min(group_xs) + pad * 2, 1),
            'height': round(max(group_ys) - min(group_ys) + pad * 2, 1),
            'cx': round(cx, 1),
            'cy': round(cy, 1),
            'labelX': round(cx, 1),
            'labelY': round(cy - 45, 1),
        })

    clouds = []
    for neighbourhood, items in by_neighbourhood.items():
        cx = sum(item['x'] for item in items) / len(items)
        cy = sum(item['y'] for item in items) / len(items)
        radius = max(
            max(math.hypot(item['x'] - cx, item['y'] - cy) for item in items) + 24,
            28,
        )
        label = items[0]['topic_label'] or 'Подтема не уточнена'
        clouds.append({
            'id': neighbourhood,
            'cluster': items[0]['cluster'],
            'label': label,
            'color': items[0]['color'],
            'count': len(items),
            'x': round(cx, 1),
            'y': round(cy, 1),
            'radius': round(radius, 1),
            'labelY': round(cy - radius - 6, 1),
            'outline': [],
        })

    return {'mode': 'topics', 'nodes': nodes, 'clusters': clusters, 'clouds': clouds}


def build_topics_ring(channels):
    from collections import Counter

    region_counts = Counter(
        (c.region or 'Без региона')
        for c in channels
        if (c.topic_group or 'other_group') in GENERAL_GROUPS
    )
    top_regions = {name for name, _ in region_counts.most_common(8)}

    buckets = {}
    labels = {}
    kinds = {}
    for c in channels:
        group = c.topic_group or 'other_group'
        if group in GENERAL_GROUPS:
            region = c.region or 'Без региона'
            visible = region if region in top_regions else 'Другие регионы'
            key = f'reg:{visible}'
            label = visible
            kind = 'region'
        else:
            key = f'grp:{group}'
            label = c.topic_group_label or group
            kind = 'topic'
        buckets.setdefault(key, []).append(c)
        labels[key] = label
        kinds[key] = kind

    ordered = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    count = max(1, len(ordered))
    ring = 820.0 if count > 1 else 0.0

    groups = []
    nodes = []
    for index, (key, items) in enumerate(ordered):
        angle = 2 * math.pi * index / count
        cx = ring * math.cos(angle)
        cy = ring * math.sin(angle)
        groups.append({
            'name': key,
            'label': labels[key],
            'kind': kinds[key],
            'count': len(items),
            'x': round(cx, 1),
            'y': round(cy, 1),
        })
        items.sort(key=lambda c: -(c.subscribers or 0))
        for j, c in enumerate(items):
            seed = zlib.crc32(c.username.encode('utf-8'))
            jitter_angle = ((seed % 1000) / 1000.0 - 0.5) * 0.9
            jitter_radius = 0.82 + ((seed >> 10) % 1000) / 1000.0 * 0.36
            spiral = j * 2.39996323 + jitter_angle
            radius = 24.0 * math.sqrt(j + 1) * jitter_radius
            nodes.append(node_payload(
                c,
                cx + radius * math.cos(spiral),
                cy + radius * math.sin(spiral),
            ))

    return {'mode': 'topics', 'nodes': nodes, 'groups': groups}


def build_regions(channels):
    """Сохраняем раскладку на силуэте России, обновляя только метки каналов."""
    by_username = {
        (c.username or '').lower(): c
        for c in channels
    }
    try:
        with open(ORIGINAL_LAYOUT_PATH, encoding='utf-8') as f:
            original = json.load(f)
        layout = original.get('regions')
    except (OSError, ValueError):
        layout = None

    if layout and layout.get('nodes'):
        nodes = []
        for source in layout['nodes']:
            channel = by_username.get((source.get('username') or '').lower())
            if channel is None:
                continue
            payload = node_payload(channel, source.get('x', 0), source.get('y', 0))
            payload.update({
                'radius': source.get('radius'),
                'cluster': source.get('cluster'),
                'neighbourhood': source.get('neighbourhood'),
                'color': group_color(channel.topic_group),
            })
            nodes.append(payload)
        layout = dict(layout)
        layout['mode'] = 'regions'
        layout['nodes'] = nodes
        return layout

    return build_regions_ring(channels)


def build_regions_ring(channels):
    from collections import Counter

    buckets = {}
    for channel in channels:
        key = channel.region or 'Без региона'
        buckets.setdefault(key, []).append(channel)

    ordered = sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    count = max(1, len(ordered))
    ring = 820.0 if count > 1 else 0.0

    groups = []
    nodes = []
    for index, (region, items) in enumerate(ordered):
        angle = 2 * math.pi * index / count
        cx = ring * math.cos(angle)
        cy = ring * math.sin(angle)
        groups.append({
            'name': region,
            'label': region,
            'kind': 'region',
            'count': len(items),
            'x': round(cx, 1),
            'y': round(cy, 1),
        })
        items.sort(key=lambda c: -(c.subscribers or 0))
        for j, channel in enumerate(items):
            seed = zlib.crc32(channel.username.encode('utf-8'))
            jitter_angle = ((seed % 1000) / 1000.0 - 0.5) * 0.9
            jitter_radius = 0.82 + ((seed >> 10) % 1000) / 1000.0 * 0.36
            spiral = j * 2.39996323 + jitter_angle
            radius = 24.0 * math.sqrt(j + 1) * jitter_radius
            nodes.append(node_payload(
                channel,
                cx + radius * math.cos(spiral),
                cy + radius * math.sin(spiral),
            ))

    return {'mode': 'regions', 'nodes': nodes, 'groups': groups}


def build_semantic(channels):
    from sklearn.cluster import KMeans
    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.manifold import TSNE

    docs = [
        f'{c.name or ""} {c.username}'.strip() or c.username
        for c in channels
    ]

    vectorizer = TfidfVectorizer(
        max_features=6000,
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
        stop_words=STOP_WORDS,
    )
    matrix = vectorizer.fit_transform(docs)

    n_components = min(40, max(2, min(matrix.shape) - 1))
    reduced = TruncatedSVD(n_components=n_components, random_state=42).fit_transform(matrix)

    perplexity = max(5, min(30, len(channels) // 20))
    points = TSNE(
        n_components=2,
        perplexity=perplexity,
        init='pca',
        learning_rate='auto',
        random_state=42,
    ).fit_transform(reduced)

    xs = points[:, 0]
    ys = points[:, 1]
    span_x = float(xs.max() - xs.min()) or 1.0
    span_y = float(ys.max() - ys.min()) or 1.0
    scale = 1800.0 / max(span_x, span_y)
    center_x = (float(xs.max()) + float(xs.min())) / 2
    center_y = (float(ys.max()) + float(ys.min())) / 2

    n_clusters = min(18, max(4, len(channels) // 40))
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    labels = kmeans.fit_predict(reduced)

    terms = vectorizer.get_feature_names_out()
    cluster_groups = []
    for cluster_id in range(n_clusters):
        idx = [i for i, label in enumerate(labels) if label == cluster_id]
        if not idx:
            continue

        mean = matrix[idx].mean(axis=0)
        mean = mean.A1 if hasattr(mean, 'A1') else mean
        top_idx = mean.argsort()[-6:][::-1]
        words = [terms[i] for i in top_idx if len(terms[i]) > 3][:4]
        label = ' · '.join(words) if words else f'Кластер {cluster_id + 1}'

        cx = sum(float(xs[i]) for i in idx) / len(idx)
        cy = sum(float(ys[i]) for i in idx) / len(idx)

        cluster_groups.append({
            'name': f'cl:{cluster_id}',
            'label': label,
            'kind': 'cluster',
            'count': len(idx),
            'x': round((cx - center_x) * scale, 1),
            'y': round((cy - center_y) * scale, 1),
        })

    nodes = []
    for i, c in enumerate(channels):
        payload = node_payload(
            c,
            (float(xs[i]) - center_x) * scale,
            (float(ys[i]) - center_y) * scale,
        )
        payload['cluster'] = int(labels[i])
        nodes.append(payload)

    return {'mode': 'semantic', 'nodes': nodes, 'groups': cluster_groups}


def main():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    with app.app_context():
        channels = TgChannel.query.all()
        if not channels:
            raise SystemExit('Нет каналов в tg_channels — сначала импортируйте дамп')

        print('каналов:', len(channels))
        started = time.time()

        topics = build_topics(channels)
        if topics.get('clusters'):
            print(
                'topics (t-SNE 11v2):', len(topics['nodes']), 'точек,',
                len(topics['clusters']), 'кластеров,', len(topics['clouds']), 'облаков',
            )
        else:
            print(
                'topics (ring fallback):', len(topics['nodes']), 'точек,',
                len(topics.get('groups', [])), 'островов',
            )

        regions = build_regions(channels)
        print(
            'regions:', len(regions['nodes']), 'точек,',
            len(regions.get('clusters', regions.get('groups', []))), 'кластеров',
        )

        semantic = build_semantic(channels)
        print('semantic:', len(semantic['nodes']), 'точек,', len(semantic['groups']), 'кластеров')

        os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
        with open(OUT_PATH, 'w', encoding='utf-8') as f:
            json.dump({
                'generated_at': int(time.time()),
                'taxonomy_version': '11v2',
                'topics': topics,
                'regions': regions,
                'semantic': semantic,
            }, f, ensure_ascii=False)

        print(f'сохранено: {OUT_PATH} ({os.path.getsize(OUT_PATH) / 1024:.0f} КБ)')
        print(f'за {time.time() - started:.1f} с')


if __name__ == '__main__':
    main()
