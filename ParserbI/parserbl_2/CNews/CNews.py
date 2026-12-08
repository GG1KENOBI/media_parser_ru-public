"""CNews: RSS-лента и текст новости."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://www.cnews.ru/inc/rss/news.xml'
SOURCE_ID = 99
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = ('article', 'div.article__body')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=40)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=500,
    )
