"""Росбалт: Next.js-данные сайта, с обходом JS-cookie challenge."""

import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

BASE = 'https://www.rosbalt.ru/'
SOURCE_ID = 12
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0 Safari/537.36'
)
_SESSION = None


def _jhash(value):
    x = 123456789
    result = 0
    for index in range(1677696):
        x = ((x + value) ^ (x + (x % 3) + (x % 17) + value) ^ index) % 16776960
        if x % 117 == 0:
            result = (result + 1) % 1111
    return result


def _solve_challenge(session):
    raw = session.cookies.get('__js_p_') or '0,1800,0,0,0'
    try:
        code = int(raw.split(',')[0])
    except (TypeError, ValueError):
        code = 0
    session.cookies.set(
        '__jhash_', str(_jhash(code)), domain='www.rosbalt.ru', path='/',
    )
    session.cookies.set(
        '__jua_', quote(UA, safe=''), domain='www.rosbalt.ru', path='/',
    )


def _request(session, url):
    response = session.get(url, timeout=25)
    sample = response.text[:30000]
    if len(response.content) < 30000 and 'get_jhash' in sample:
        _solve_challenge(session)
        response = session.get(url, timeout=25)
    response.raise_for_status()
    return response


def _get_session():
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
        _SESSION.headers.update({
            'User-Agent': UA,
            'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
        })
        _request(_SESSION, BASE)
    return _SESSION


def _next_data(response):
    soup = BeautifulSoup(response.content, 'html.parser')
    node = soup.find('script', id='__NEXT_DATA__')
    if node is None or not node.string:
        return {}
    try:
        return json.loads(node.string)
    except ValueError:
        return {}


def _collect_matters(value, result):
    if isinstance(value, dict):
        if all(key in value for key in ('id', 'title', 'published_at', 'path')):
            result[value['id']] = value
        for child in value.values():
            _collect_matters(child, result)
    elif isinstance(value, list):
        for child in value:
            _collect_matters(child, result)


def _format_date(value):
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return moment.strftime('%d.%m.%Y %H:%M')
    except (TypeError, ValueError):
        return datetime.now().strftime('%d.%m.%Y %H:%M')


def _clean(value):
    return re.sub(r'\s+', ' ', (value or '')).strip()


def _html_to_text(value):
    soup = BeautifulSoup(str(value or ''), 'html.parser')
    for tag in soup(['script', 'style']):
        tag.decompose()
    chunks = [
        tag.get_text(' ', strip=True)
        for tag in soup.find_all(['p', 'h2', 'h3', 'blockquote'])
        if len(tag.get_text(' ', strip=True)) > 15
    ]
    text = '\n'.join(chunks)
    if not text:
        text = soup.get_text('\n', strip=True)
    return re.sub(r'\n{2,}', '\n', text).strip()


def _matter_text(matter):
    text = _clean(matter.get('text'))
    if text:
        return text
    chunks = []
    for block in matter.get('content_blocks') or []:
        if isinstance(block, dict):
            chunks.append(_html_to_text(block.get('text')))
    text = '\n'.join(part for part in chunks if part)
    if not text:
        text = _clean(matter.get('lead'))
    return text[:30000]


def get_links():
    session = _get_session()
    data = _next_data(_request(session, BASE))
    matters = {}
    _collect_matters(data.get('props', {}).get('pageProps', {}), matters)
    rows = sorted(
        matters.values(),
        key=lambda item: item.get('published_at') or '',
        reverse=True,
    )
    for matter in rows[:40]:
        path = matter.get('path') or ''
        url = urljoin(BASE, path)
        title = _clean(matter.get('title'))
        if not url or not title:
            continue
        yield (
            url,
            title,
            _format_date(matter.get('published_at')),
            _clean(matter.get('lead')),
        )


def get_resume(link):
    try:
        response = _request(_get_session(), link[0])
    except requests.RequestException:
        return None
    data = _next_data(response)
    matters = {}
    _collect_matters(data.get('props', {}).get('pageProps', {}), matters)
    target = None
    for matter in matters.values():
        if urljoin(BASE, matter.get('path') or '') == link[0]:
            target = matter
            break
    if target is None and matters:
        target = next(iter(matters.values()))
    if target is None:
        return None
    title = _clean(target.get('title')) or link[1]
    text = _matter_text(target)
    if not text:
        return None
    date = _format_date(target.get('published_at') or link[2])
    return {
        'caption': title,
        'text': text,
        'loadDate': date,
        'pubDate': date,
        'source': SOURCE_ID,
        'url': link[0],
    }
