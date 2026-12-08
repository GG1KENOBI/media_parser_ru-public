"""Kremlin.ru: новости президента, HTML без RSS."""

import os
import re
import sys
from datetime import datetime

import requests
from bs4 import BeautifulSoup

BASE = 'http://kremlin.ru'
LIST_URL = BASE + '/events/president/news'
SOURCE_ID = 95
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0 Safari/537.36'
)
MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}


def _clean(value):
    return re.sub(r'\s+', ' ', (value or '')).strip()


def _parse_date(soup):
    candidates = []
    for tag in soup.find_all('time'):
        text = _clean(tag.get_text(' ', strip=True))
        match = re.search(
            r'(\d{1,2})\s+([А-Яа-яЁё]+)\s+(\d{4})\s+года'
            r'(?:,\s*(\d{1,2}):(\d{2}))?',
            text,
        )
        if not match:
            continue
        month = MONTHS.get(match.group(2).lower())
        if not month:
            continue
        try:
            value = datetime(
                int(match.group(3)), month, int(match.group(1)),
                int(match.group(4) or 0), int(match.group(5) or 0),
            )
        except ValueError:
            continue
        candidates.append((bool(match.group(4)), value))
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1].strftime('%d.%m.%Y %H:%M')
    return datetime.now().strftime('%d.%m.%Y %H:%M')


def _extract_text(soup):
    node = soup.select_one('div.entry-content')
    if node is None:
        node = soup.select_one('article')
    if node is None:
        return ''
    chunks = [
        tag.get_text(' ', strip=True)
        for tag in node.find_all(['p', 'h2', 'h3'])
        if len(tag.get_text(' ', strip=True)) > 20
    ]
    text = '\n'.join(chunks)
    if len(text) < 300:
        text = node.get_text('\n', strip=True)
    text = re.sub(r'\n{2,}', '\n', text).strip()
    return text[:30000]


def get_links():
    response = requests.get(
        LIST_URL, timeout=25, headers={'User-Agent': UA},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.content, 'html.parser')
    seen = set()
    for anchor in soup.find_all('a', href=True):
        href = (anchor.get('href') or '').split('?')[0]
        if not re.fullmatch(r'/events/president/news/\d+', href):
            continue
        url = BASE + href
        if url in seen:
            continue
        seen.add(url)
        yield url, '', '', ''
        if len(seen) >= 20:
            break


def get_resume(link):
    try:
        response = requests.get(
            link[0], timeout=25, headers={'User-Agent': UA},
        )
        response.raise_for_status()
    except requests.RequestException:
        return None
    soup = BeautifulSoup(response.content, 'html.parser')
    title_node = soup.find('h1')
    title = _clean(title_node.get_text(' ', strip=True)) if title_node else ''
    if not title:
        return None
    text = _extract_text(soup)
    if not text:
        return None
    return {
        'caption': title,
        'text': text,
        'loadDate': _parse_date(soup),
        'pubDate': _parse_date(soup),
        'source': SOURCE_ID,
        'url': link[0],
    }
