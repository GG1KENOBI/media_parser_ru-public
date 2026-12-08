"""Ridus: RSS-лента и полный текст статьи."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://www.ridus.ru/rss/news'
SOURCE_ID = 103
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = (
    'div.article__container',
    'div.text.typography',
    'article',
)


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=40)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=500,
    )
