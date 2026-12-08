"""Правительство РФ: официальная RSS-лента и полный текст сообщения."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'http://government.ru/all/rss/'
SOURCE_ID = 94
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = ('div.reader_article_body', 'div[itemprop="articleBody"]')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=30)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=1000,
    )
