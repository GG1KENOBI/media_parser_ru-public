from web.services import parsers_service as ps
from web.services import tg_posts_service as tg

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Заголовок новости</title><link>https://t.me/testchan/123</link>
<pubDate>Mon, 16 Nov 2026 11:01:22 GMT</pubDate>
<description>&lt;p&gt;Текст поста&lt;br&gt;вторая строка&lt;/p&gt;</description></item>
</channel></rss>"""

TME = """<html><body>
<div class="tgme_widget_message">
  <a class="tgme_widget_message_date" href="https://t.me/testchan/123"><time datetime="2026-11-16T11:01:22+00:00"></time></a>
  <div class="tgme_widget_message_text">Текст поста<br>вторая строка</div>
  <span class="tgme_widget_message_views">12.3K</span>
</div>
</body></html>"""


def test_parse_rss():
    posts = tg._parse_rss(RSS)
    assert len(posts) == 1
    p = posts[0]
    assert p['tg_message_id'] == 123
    assert p['url'] == 'https://t.me/testchan/123'
    assert 'Текст поста' in p['text']
    assert p['posted_at'].startswith('2026-11-16')


def test_parse_tme_html():
    posts = tg._parse_tme_html(TME, 'testchan')
    assert len(posts) == 1
    p = posts[0]
    assert p['tg_message_id'] == 123
    assert p['views'] == 12300
    assert 'вторая строка' in p['text']


class FakeCur:
    def __init__(self, exists):
        self.exists = exists
        self.queries = []

    def execute(self, q, params=None):
        self.queries.append((q, params))

    def fetchone(self):
        return (1,) if self.exists else None


def test_insert_resume_duplicate():
    cur = FakeCur(exists=True)
    resume = {'caption': 'c', 'text': 't', 'source': 74, 'pubDate': '16.11.2026 11:01'}
    assert ps._insert_resume(cur, resume) == 'duplicate'
    assert len(cur.queries) == 1  # только проверка, без INSERT


def test_insert_resume_added():
    cur = FakeCur(exists=False)
    resume = {'caption': 'c', 'text': 't', 'source': 74, 'pubDate': '16.11.2026 11:01'}
    assert ps._insert_resume(cur, resume) == 'added'
    assert len(cur.queries) == 2  # проверка + INSERT
