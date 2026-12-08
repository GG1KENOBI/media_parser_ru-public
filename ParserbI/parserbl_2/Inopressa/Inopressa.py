"""Инопресса: RSS-лента (лента не обновляется с 2021 года)."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://www.inopressa.ru/rss'
SOURCE_ID = 29
TEXT_TAGS = ('description', 'content:encoded')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=20)


def get_resume(link):
    return build_resume(link, SOURCE_ID)
