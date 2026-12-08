#!/usr/bin/env python3
"""
VPS-relay для сбора постов Telegram там, где t.me доступен.

Запускается на VPS (вне блокировки). Приложение GeNA ходит сюда за постами
(TG_TRANSPORT=relay, TG_RELAY_URL=http://vps:8090).

Зависимости на VPS:  pip install requests beautifulsoup4
Запуск:           TG_RELAY_TOKEN=secret PORT=8090 python tg_relay.py

Эндпоинты:
  GET /health
  GET /posts?channel=<username>     -> {"posts": [...]}
Заголовок X-Relay-Token (или ?token=) должен совпадать с TG_RELAY_TOKEN.
"""

import json
import os
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

TOKEN = os.environ.get('TG_RELAY_TOKEN', '')
PORT = int(os.environ.get('PORT', '8090'))
_MSG_RE = re.compile(r'/(\d+)(?:\?|$)')


def _strip(html):
    soup = BeautifulSoup(html or '', 'html.parser')
    for br in soup.find_all('br'):
        br.replace_with('\n')
    return re.sub(r'\n{3,}', '\n\n', soup.get_text()).strip()


def _fmt(dt):
    if dt is None:
        return ''
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S+00')


def fetch(channel):
    resp = requests.get(f'https://t.me/s/{channel}', timeout=25,
                        headers={'User-Agent': 'Mozilla/5.0'})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, 'html.parser')
    posts = []
    for node in soup.select('.tgme_widget_message'):
        date = node.select_one('.tgme_widget_message_date')
        href = date.get('href', '') if date else ''
        m = _MSG_RE.search(href)
        if not m:
            continue
        text_node = node.select_one('.tgme_widget_message_text')
        text = _strip(str(text_node)) if text_node else ''
        views = None
        v = node.select_one('.tgme_widget_message_views')
        if v:
            raw = v.get_text(strip=True).replace(' ', '')
            mult = 1
            if raw.endswith('K'):
                mult, raw = 1000, raw[:-1]
            elif raw.endswith('M'):
                mult, raw = 1000000, raw[:-1]
            try:
                views = int(float(raw.replace(',', '.')) * mult)
            except ValueError:
                views = None
        dt = None
        t = node.select_one('time[datetime]')
        if t:
            try:
                dt = datetime.fromisoformat(t['datetime'].replace('Z', '+00:00'))
            except (ValueError, KeyError):
                dt = None
        posts.append({
            'tg_message_id': int(m.group(1)),
            'url': href,
            'text': text,
            'title': text.splitlines()[0] if text else '',
            'posted_at': _fmt(dt),
            'views': views,
        })
    return posts


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self, query):
        if not TOKEN:
            return True
        supplied = self.headers.get('X-Relay-Token') or query.get('token', [''])[0]
        return supplied == TOKEN

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == '/health':
            self._send(200, {'ok': True})
            return
        if parsed.path == '/posts':
            if not self._auth(query):
                self._send(403, {'error': 'bad token'})
                return
            channel = (query.get('channel', [''])[0] or '').strip().lstrip('@')
            if not channel:
                self._send(400, {'error': 'channel required'})
                return
            try:
                self._send(200, {'posts': fetch(channel)})
            except Exception as exc:
                self._send(502, {'error': str(exc)})
            return
        self._send(404, {'error': 'not found'})

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    print(f'TG relay on :{PORT} (token {"set" if TOKEN else "unset"})')
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
