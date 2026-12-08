import json
import sys
import os
from datetime import datetime
from bs4 import BeautifulSoup
import requests
import fake_useragent
import pytz

# Добавляем путь к корню ParserbI для импорта selenium_helper
sys.path.append(os.path.join(os.path.dirname(__file__), '..', '..'))
from selenium_helper import get_page_source


def get_links():
    """Получает ссылки из RSS Ведомостей (RSS работает без JS)."""
    ua = fake_useragent.UserAgent()
    url = 'http://www.vedomosti.ru/newsline/out/rss.xml'
    data = requests.get(url, headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, 'xml')
    try:
        for item in soup.find_all("item"):
            link = item.find("link").text.strip()
            title = item.find("title").text.strip()
            pubDate = item.find("pubDate").text.strip()
            date_obj = datetime.strptime(pubDate, "%a, %d %b %Y %H:%M:%S %z")
            date_obj_utc = date_obj.astimezone(pytz.utc)
            formatted_date = date_obj_utc.strftime("%d.%m.%Y %H:%M")
            yield link, title, formatted_date
    except Exception as e:
        print(f"Error: {e}")


def get_resume(link):
    """Загружает статью через Selenium (обход paywall через JS-рендеринг)."""
    html = get_page_source(link[0], wait_selector='p', wait_timeout=15)
    if not html:
        return None

    soup = BeautifulSoup(html, 'html.parser')
    try:
        text = ''
        # Основной селектор Ведомостей
        paragraphs = soup.find_all('p', class_='box-paragraph__text')
        if paragraphs:
            for p in paragraphs:
                text += p.get_text(strip=True) + '\n'
        else:
            # Fallback селекторы
            article = soup.find('div', class_='article__text')
            if not article:
                article = soup.find('div', class_='article-boxes-list')
            if article:
                for p in article.find_all('p'):
                    text += p.get_text(strip=True) + '\n'

        if not text.strip():
            text = None
    except:
        text = None

    resume = {
        "caption": link[1],
        "text": text if text else None,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 76,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_vedomosti.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
