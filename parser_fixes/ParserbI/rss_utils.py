"""Общие помощники для простых RSS-парсеров ParserbI."""

import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup

UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0 Safari/537.36'
)


def _clean_html(value):
    if not value:
        return ''
    soup = BeautifulSoup(str(value), 'html.parser')
    for tag in soup(['script', 'style']):
        tag.decompose()
    return re.sub(r'\s+', ' ', soup.get_text(' ', strip=True)).strip()


def _format_date(value):
    if not value:
        return datetime.now().strftime('%d.%m.%Y %H:%M')
    try:
        dt = parsedate_to_datetime(str(value).strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        # PDate в базе — московское время, как у остальных парсеров.
        return dt.astimezone().strftime('%d.%m.%Y %H:%M')
    except Exception:
        return datetime.now().strftime('%d.%m.%Y %H:%M')


def fetch_links(url, text_tags=('description',), timeout=25, limit=None):
    """Вернуть (url, title, date, text) из RSS-ленты.

    Некоторые сайты (например, iz.ru) периодически отдают 403/429
    при частых запросах. Делаем несколько коротких повторов.
    """
    last_error = None
    response = None
    for attempt in range(3):
        try:
            response = requests.get(
                url,
                timeout=timeout,
                headers={
                    'User-Agent': UA,
                    'Accept': 'application/rss+xml, application/xml, text/xml, */*',
                },
            )
            response.raise_for_status()
            last_error = None
            break
        except requests.RequestException as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(2 + attempt * 2)
    if response is None or last_error is not None:
        raise last_error
    soup = BeautifulSoup(response.content, 'xml')
    emitted = 0
    for item in soup.find_all('item'):
        link_node = item.find('link')
        title_node = item.find('title')
        link = (link_node.text if link_node else '').strip()
        title = (title_node.text if title_node else '').strip()
        if not link or not title:
            continue
        text = ''
        for tag in text_tags:
            node = item.find(tag)
            if node and (node.text or '').strip():
                text = _clean_html(node.text)
                break
        if not text:
            text = title
        pub = item.find('pubDate')
        yield link, title, _format_date(pub.text if pub else ''), text
        emitted += 1
        if limit and emitted >= limit:
            break


def fetch_article_text(url, selectors=(), timeout=20, min_length=300):
    """Достать основной текст статьи по CSS-селекторам.

    Если внутри выбранного блока нет <p>, берём текст блока целиком:
    так работают, например, Inosmi и BFM.
    """
    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={
                'User-Agent': UA,
                'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
            },
        )
        response.raise_for_status()
    except requests.RequestException:
        return ''
    soup = BeautifulSoup(response.content, 'html.parser')
    best = ''
    for selector in selectors:
        try:
            node = soup.select_one(selector)
        except Exception:
            continue
        if node is None:
            continue
        paragraphs = [
            tag.get_text(' ', strip=True)
            for tag in node.find_all(['p', 'h2', 'h3'])
            if len(tag.get_text(' ', strip=True)) > 20
        ]
        text = '\n'.join(paragraphs)
        if len(text) < min_length:
            raw = node.get_text('\n', strip=True)
            raw = re.sub(r'\n{2,}', '\n', raw)
            if len(raw) > len(text):
                text = raw
        if len(text) > len(best):
            best = text
    return best.strip()


def build_resume(link, source_id, selectors=(), min_description=0, max_text=30000):
    """Собрать запись; при коротком RSS-анонсе добрать текст статьи."""
    text = link[3] if len(link) > 3 and link[3] else link[1]
    if selectors and len(text) < min_description:
        article = fetch_article_text(link[0], selectors)
        if len(article) > len(text):
            text = article
    if max_text and len(text) > max_text:
        text = text[:max_text].rsplit(' ', 1)[0] + '…'
    return {
        'caption': link[1],
        'text': text,
        'loadDate': link[2],
        'pubDate': link[2],
        'source': source_id,
        'url': link[0],
    }
