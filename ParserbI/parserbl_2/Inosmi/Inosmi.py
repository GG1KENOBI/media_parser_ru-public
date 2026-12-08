"""ИноСМИ: рабочая RSS-лента и текст статьи."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://inosmi.ru/export/rss2/index.xml?page_type=google_newsstand'
SOURCE_ID = 28
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = ('div.article__body', 'div.layout-article__main')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=40)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=500,
    )
