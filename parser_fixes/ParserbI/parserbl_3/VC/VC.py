"""VC.ru: RSS-лента и текст материала."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://vc.ru/rss'
SOURCE_ID = 105
TEXT_TAGS = ('description', 'content:encoded')
SELECTORS = ('div.content', 'div.entry', 'article')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS, limit=30)


def get_resume(link):
    return build_resume(
        link, SOURCE_ID, selectors=SELECTORS, min_description=500,
    )
