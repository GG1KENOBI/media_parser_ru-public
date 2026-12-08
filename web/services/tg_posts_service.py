"""
Инкрементальный сбор постов Telegram-каналов.

Telegram недоступен с ряда IP, поэтому сбор идёт через настраиваемый
транспорт (TG_TRANSPORT):
  * rsshub  — публичные зеркала RSSHub (без VPS и без учётных данных);
  * relay   — собственный VPS-relay (tools/tg_relay.py), отдаёт JSON;
  * proxy   — t.me/s/ через HTTP/SOCKS-прокси (TG_HTTP_PROXY);
  * direct  — t.me/s/ напрямую (если доступен).

Посты сохраняются в tg_posts (дедуп по канал+message), просмотры обновляются.
"""

import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup
from sqlalchemy import func, or_

from ..config import (
    TG_HTTP_PROXY,
    TG_POSTS_BATCH,
    TG_POSTS_INTERVAL_MIN,
    TG_RELAY_TOKEN,
    TG_RELAY_URL,
    TG_RSSHUB_URLS,
    TG_TRANSPORT,
)
from ..database import TgChannel, TgPost, db
from . import ai_text_service, tg_spam_service

log = logging.getLogger(__name__)

_MESSAGE_ID_RE = re.compile(r"/(\d+)(?:\?|$)")


def _strip_html(html):
    if not html:
        return ''
    soup = BeautifulSoup(html, 'html.parser')
    for br in soup.find_all('br'):
        br.replace_with('\n')
    text = soup.get_text()
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def _fmt_dt(dt):
    if dt is None:
        return ''
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S+00')


def _parse_rss(xml_text):
    import xml.etree.ElementTree as ET
    posts = []
    root = ET.fromstring(xml_text)
    for item in root.findall('.//item'):
        link = (item.findtext('link') or '').strip()
        m = _MESSAGE_ID_RE.search(link)
        if not m:
            continue
        text = _strip_html(item.findtext('description') or '')
        title = (item.findtext('title') or '').strip()
        pub = item.findtext('pubDate')
        dt = None
        if pub:
            try:
                dt = parsedate_to_datetime(pub)
            except (ValueError, TypeError):
                dt = None
        posts.append({
            'tg_message_id': int(m.group(1)),
            'url': link,
            'text': text,
            'title': title or (text.splitlines()[0] if text else ''),
            'posted_at': _fmt_dt(dt),
            'views': None,
        })
    return posts


def _parse_tme_html(html, username):
    posts = []
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup.select('.tgme_widget_message'):
        link_node = node.select_one('.tgme_widget_message_date')
        href = link_node.get('href', '') if link_node else ''
        m = _MESSAGE_ID_RE.search(href)
        if not m:
            continue
        text_node = node.select_one('.tgme_widget_message_text')
        text = _strip_html(str(text_node)) if text_node else ''
        views_node = node.select_one('.tgme_widget_message_views')
        views = None
        if views_node:
            raw = views_node.get_text(strip=True).replace(' ', '')
            mult = 1
            if raw.endswith('K'):
                mult, raw = 1000, raw[:-1]
            elif raw.endswith('M'):
                mult, raw = 1000000, raw[:-1]
            try:
                views = int(float(raw.replace(',', '.')) * mult)
            except ValueError:
                views = None
        dt = None
        time_node = node.select_one('time[datetime]')
        if time_node:
            try:
                dt = datetime.fromisoformat(time_node['datetime'].replace('Z', '+00:00'))
            except (ValueError, KeyError):
                dt = None
        posts.append({
            'tg_message_id': int(m.group(1)),
            'url': href or f'https://t.me/{username}/{m.group(1)}',
            'text': text,
            'title': text.splitlines()[0] if text else '',
            'posted_at': _fmt_dt(dt),
            'views': views,
        })
    return posts


def fetch_posts(username, transport=None):
    transport = transport or TG_TRANSPORT
    if transport == 'rsshub':
        last_err = None
        for base in TG_RSSHUB_URLS:
            try:
                resp = requests.get(
                    f'{base.rstrip("/")}/telegram/channel/{username}', timeout=25
                )
                resp.raise_for_status()
                return _parse_rss(resp.text)
            except Exception as exc:
                last_err = exc
                continue
        raise RuntimeError(f'RSSHub недоступен: {last_err}')

    if transport == 'relay':
        if not TG_RELAY_URL:
            raise RuntimeError('TG_RELAY_URL не задан')
        headers = {'X-Relay-Token': TG_RELAY_TOKEN} if TG_RELAY_TOKEN else {}
        resp = requests.get(
            f'{TG_RELAY_URL.rstrip("/")}/posts',
            params={'channel': username},
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get('posts', [])

    proxies = {'http': TG_HTTP_PROXY, 'https': TG_HTTP_PROXY} if (
        transport == 'proxy' and TG_HTTP_PROXY
    ) else None
    resp = requests.get(f'https://t.me/s/{username}', timeout=25, proxies=proxies)
    resp.raise_for_status()
    return _parse_tme_html(resp.text, username)


def sync_channel(channel, transport=None):
    """Собрать новые посты канала и обновить просмотры. Возвращает (added, updated)."""
    posts = fetch_posts(channel.username, transport=transport)
    last_id = channel.tg_last_message_id or 0
    added = updated = 0
    max_id = last_id
    for post in posts:
        mid = post.get('tg_message_id')
        if not mid:
            continue
        max_id = max(max_id, mid)
        existing = TgPost.query.filter_by(
            channel_id=channel.id, tg_message_id=mid
        ).first()
        if existing:
            if post.get('views') is not None:
                existing.views = post['views']
            if post.get('text') and not existing.text:
                existing.text = post['text']
            updated += 1
        else:
            row = TgPost(
                channel_id=channel.id,
                channel_username=channel.username,
                tg_message_id=mid,
                url=post.get('url') or f'https://t.me/{channel.username}/{mid}',
                text=post.get('text') or '',
                title=post.get('title') or '',
                posted_at=post.get('posted_at') or '',
                views=post.get('views'),
            )
            tg_spam_service.apply_to_post(row)
            ai_text_service.apply_to_post(row)
            db.session.add(row)
            added += 1
    channel.tg_last_message_id = max_id
    channel.tg_last_sync_at = datetime.utcnow()
    channel.tg_last_error = None
    db.session.commit()
    return added, updated


def sync_batch(reporter=None, limit=None, transport=None):
    """Партия каналов, которым пора обновиться."""
    from datetime import datetime, timedelta
    limit = limit or TG_POSTS_BATCH
    now = datetime.utcnow()
    candidates = (
        TgChannel.query
        .filter_by(is_active=True, tg_monitor=True)
        .order_by(TgChannel.tg_last_sync_at.asc().nullsfirst())
        .limit(max(limit * 4, limit))
        .all()
    )
    channels = []
    for channel in candidates:
        interval = channel.tg_interval_min or 30
        if channel.tg_last_sync_at is None or now - channel.tg_last_sync_at >= timedelta(minutes=interval):
            channels.append(channel)
        if len(channels) >= limit:
            break
    total_added = total_updated = errors = 0
    for index, channel in enumerate(channels):
        if reporter:
            reporter.update(
                int(index / max(len(channels), 1) * 100),
                f'@{channel.username} ({index + 1}/{len(channels)})',
            )
        try:
            added, updated = sync_channel(channel, transport=transport)
            total_added += added
            total_updated += updated
        except Exception as exc:
            errors += 1
            channel.tg_last_error = str(exc)[:500]
            channel.tg_last_sync_at = datetime.utcnow()
            db.session.commit()
            log.warning('TG sync @%s: %s', channel.username, exc)
        time.sleep(1.0)
    return {
        'channels': len(channels),
        'added': total_added,
        'updated': total_updated,
        'errors': errors,
    }


def stats():
    from datetime import datetime
    today = datetime.now().strftime('%Y-%m-%d')
    total = TgPost.query.count()
    today_count = TgPost.query.filter(TgPost.posted_at.like(f'{today}%')).count()
    monitored = TgChannel.query.filter_by(tg_monitor=True).count()
    errors = TgChannel.query.filter(
        TgChannel.tg_last_error.isnot(None), TgChannel.tg_last_error != ''
    ).count()
    synced = TgChannel.query.filter(TgChannel.tg_last_sync_at.isnot(None)).count()
    last = db.session.query(func.max(TgChannel.tg_last_sync_at)).scalar()
    return {
        'total': total,
        'today': today_count,
        'monitored': monitored,
        'errors': errors,
        'synced': synced,
        'last_sync': last.isoformat() if last else None,
        'spam': TgPost.query.filter_by(spam_label='spam').count(),
        'review': TgPost.query.filter_by(spam_label='review').count(),
        'clean': TgPost.query.filter_by(spam_label='clean').count(),
        'unchecked': TgPost.query.filter(
            or_(TgPost.spam_label.is_(None), TgPost.spam_label == '')
        ).count(),
        'ai': TgPost.query.filter_by(ai_label='ai').count(),
        'ai_review': TgPost.query.filter_by(ai_label='review').count(),
        'ai_human': TgPost.query.filter_by(ai_label='human').count(),
        'ai_unchecked': TgPost.query.filter(
            or_(TgPost.ai_label.is_(None), TgPost.ai_label == '')
        ).count(),
    }


def moderate_post(post_id, label, user=None):
    """Ручная модерация поста: spam | review | clean."""
    label = (label or '').strip().lower()
    if label not in ('spam', 'review', 'clean'):
        raise ValueError('label должен быть spam, review или clean')

    post = db.session.get(TgPost, int(post_id))
    if post is None:
        raise LookupError('Пост не найден')

    username = getattr(user, 'username', '') if user is not None else ''
    suffix = f' ({username})' if username else ''
    notes = {
        'spam': f'manual: спам подтверждён{suffix}',
        'review': f'manual: отправлено на проверку{suffix}',
        'clean': f'manual: не спам{suffix}',
    }
    post.spam_label = label
    post.spam_score = {'spam': 1.0, 'review': 0.5, 'clean': 0.0}[label]
    post.spam_reasons = notes[label][:1000]
    post.spam_checked_at = datetime.utcnow()
    db.session.commit()
    return post.to_dict()


def settings():
    return {
        'transport': TG_TRANSPORT,
        'mirrors': TG_RSSHUB_URLS,
        'relay_url': TG_RELAY_URL,
        'batch': TG_POSTS_BATCH,
        'interval_min': TG_POSTS_INTERVAL_MIN,
    }


def monitor_channels(search='', page=1, per_page=30):
    query = TgChannel.query.filter_by(is_active=True)
    if search:
        like = f'%{search.lower()}%'
        query = query.filter(or_(
            func.lower(TgChannel.username).like(like),
            func.lower(TgChannel.name).like(like),
        ))
    total = query.count()
    rows = (
        query.order_by(TgChannel.tg_last_sync_at.asc().nullsfirst())
        .offset((page - 1) * per_page).limit(per_page).all()
    )
    ids = [c.id for c in rows]
    counts = dict(
        db.session.query(TgPost.channel_id, func.count(TgPost.id))
        .filter(TgPost.channel_id.in_(ids))
        .group_by(TgPost.channel_id).all()
    ) if ids else {}
    result = []
    for channel in rows:
        data = channel.to_dict()
        data['post_count'] = counts.get(channel.id, 0)
        result.append(data)
    return {'channels': result, 'total': total, 'page': page, 'per_page': per_page}
