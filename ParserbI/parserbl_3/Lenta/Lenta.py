import json
import sys
import os
from datetime import datetime
from bs4 import BeautifulSoup
import requests
import fake_useragent

# Добавляем путь к корню ParserbI для импорта selenium_helper
sys.path.append(os.path.join(os.path.dirname(__file__), '..', '..'))
from selenium_helper import get_page_source


def get_links():
    """Загружает главную страницу Lenta.ru через Selenium и извлекает ссылки на новости."""
    html = get_page_source('https://lenta.ru/', wait_selector='a', wait_timeout=15)
    if not html:
        return

    soup = BeautifulSoup(html, 'html.parser')
    try:
        seen_links = set()
        # Поиск карточек новостей
        for card in soup.find_all('a', href=True):
            href = card.get('href', '')
            # Фильтруем только ссылки на новости
            if '/news/' not in href and '/articles/' not in href:
                continue
            if not href.startswith('http'):
                href = 'https://lenta.ru' + href
            if href in seen_links:
                continue
            seen_links.add(href)

            title = card.get_text(strip=True)
            if not title or len(title) < 10:
                continue

            # Попытка извлечь дату из URL (lenta.ru/news/2026/03/03/...)
            try:
                parts = href.split('/')
                if len(parts) >= 6 and parts[4].isdigit():
                    year = parts[4]
                    month = parts[5]
                    day = parts[6] if len(parts) > 6 and parts[6].isdigit() else '01'
                    formatted_date = f"{day}.{month}.{year} 00:00"
                else:
                    formatted_date = datetime.now().strftime("%d.%m.%Y %H:%M")
            except:
                formatted_date = datetime.now().strftime("%d.%m.%Y %H:%M")

            yield href, title, formatted_date
    except Exception as e:
        print(f"Error in get_links: {e}")


def get_resume(link):
    """Загружает статью. Сначала пробует requests, при неудаче — Selenium."""
    ua = fake_useragent.UserAgent()
    text = None

    # Сначала пробуем requests (быстрее)
    try:
        response = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=10)
        if response.status_code == 200:
            soup = BeautifulSoup(response.content, "lxml")
            article = soup.find('div', class_='topic-body__content')
            if not article:
                article = soup.find('div', class_='article-body')
            if article:
                parts = []
                for p in article.find_all('p'):
                    parts.append(p.get_text(strip=True))
                text = '\n'.join(parts) if parts else None
    except:
        pass

    # Если requests не дал текст — используем Selenium
    if not text:
        html = get_page_source(link[0], wait_selector='p', wait_timeout=10)
        if html:
            soup = BeautifulSoup(html, 'html.parser')
            try:
                article = soup.find('div', class_='topic-body__content')
                if not article:
                    article = soup.find('div', class_='article-body')
                if not article:
                    article = soup.find('article')
                if article:
                    parts = []
                    for p in article.find_all('p'):
                        parts.append(p.get_text(strip=True))
                    text = '\n'.join(parts) if parts else None
            except:
                text = None

    resume = {
        "caption": link[1],
        "text": text,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 68,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_lenta.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
