"""РБК: полная RSS-лента вместо HTML-обхода."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://rssexport.rbc.ru/rbcnews/news/30/full.rss'
SOURCE_ID = 19
TEXT_TAGS = ('description',)


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS)


def get_resume(link):
    return build_resume(link, SOURCE_ID)
