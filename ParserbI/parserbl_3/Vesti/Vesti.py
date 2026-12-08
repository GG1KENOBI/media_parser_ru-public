"""Вести.ру: HTML через requests вместо Selenium."""

import os
import re
import sys
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = 'https://www.vesti.ru'
SOURCE_ID = 90
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0 Safari/537.36'
)


def _clean(value):
    return re.sub(r'\s+', ' ', (value or '')).strip()


def get_links():
    response = requests.get(
        BASE + '/ns/', timeout=25, headers={'User-Agent': UA},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.content, 'html.parser')
    seen = set()
    for a_tag in soup.find_all('a', href=True):
        href = a_tag.get('href', '')
        if '/ns/' not in href:
            continue
        url = urljoin(BASE, href)
        if url in seen:
            continue
        title = _clean(a_tag.get_text(' ', strip=True))
        title = re.sub(r'^\d{2}:\d{2}', '', title).strip()
        for rubric in (
            'В мире', 'Экономика', 'Общество', 'Спорт', 'Происшествия',
            'Наука', 'Культура', 'Политика',
        ):
            if title.startswith(rubric):
                title = title[len(rubric):].strip()
        if len(title) < 10:
            continue
        seen.add(url)
        yield url, title, datetime.now().strftime('%d.%m.%Y %H:%M'), ''


def get_resume(link):
    try:
        response = requests.get(
            link[0], timeout=25, headers={'User-Agent': UA},
        )
        response.raise_for_status()
    except Exception:
        return None
    soup = BeautifulSoup(response.content, 'html.parser')
    text = ''
    for selector in ('div.article__text', 'div.article-text', 'article', 'div.article-body'):
        article = soup.select_one(selector)
        if article:
            text = '\n'.join(
                p.get_text(' ', strip=True)
                for p in article.find_all('p')
                if p.get_text(strip=True)
            )
            if text:
                break
    if not text:
        text = link[1]
    return {
        'caption': link[1],
        'text': text,
        'loadDate': link[2],
        'pubDate': link[2],
        'source': SOURCE_ID,
        'url': link[0],
    }
