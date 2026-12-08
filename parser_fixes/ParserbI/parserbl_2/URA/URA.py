"""URA.news: RSS-лента и текст новости."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://ura.news/rss'
SOURCE_ID = 102
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = (
    'div[class*="publication-content"]',
    'div[class*="publication-detail__content"]',
    'article',
)


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=40)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=500,
    )
