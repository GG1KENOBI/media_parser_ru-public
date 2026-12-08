"""AiF: RSS-лента с полным текстом в full-text."""

import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from rss_utils import fetch_links, build_resume

RSS_URL = 'https://aif.ru/rss/all.php'
SOURCE_ID = 34
TEXT_TAGS = ('full-text', 'description')


def get_links():
    yield from fetch_links(RSS_URL, text_tags=TEXT_TAGS)


def get_resume(link):
    return build_resume(link, SOURCE_ID)
