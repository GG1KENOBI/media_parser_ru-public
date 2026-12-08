"""ВПК.name: RSS-лента и полный текст со страницы материала."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://vpk.name/rss/'
SOURCE_ID = 71
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = ('div.news_text', 'div.news_body', 'div[itemprop="articleBody"]')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=40)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=600,
    )
