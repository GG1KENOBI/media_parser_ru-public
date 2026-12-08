import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz
import re

MONTHS_RU = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}


def parse_ru_date(text):
    """Парсит дату вида '03 Марта 11:01'"""
    msk = pytz.timezone('Europe/Moscow')
    today = datetime.now(msk)
    try:
        m = re.match(r'(\d{1,2})\s+(\w+)\s+(\d{1,2}):(\d{2})', text.strip())
        if m:
            day = int(m.group(1))
            month_name = m.group(2).lower()
            hour = int(m.group(3))
            minute = int(m.group(4))
            month = MONTHS_RU.get(month_name, today.month)
            dt = msk.localize(datetime(today.year, month, day, hour, minute))
            return dt.strftime("%d.%m.%Y %H:%M")
    except:
        pass
    return today.strftime("%d.%m.%Y %H:%M")


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://tsargrad.tv/news'
    data = requests.get(url, headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, 'lxml')
    seen = set()

    try:
        for a_tag in soup.select('a[href*="/news/"]'):
            href = a_tag.get('href', '')
            # Пропускаем рубрики и пустые
            if '/rubric/' in href or not re.search(r'_\d+$', href):
                continue
            if not href.startswith('http'):
                href = 'https://tsargrad.tv' + href
            if href in seen:
                continue
            seen.add(href)

            title = a_tag.get_text(strip=True)
            if not title or len(title) < 10:
                continue

            # Ищем время рядом с ссылкой
            parent = a_tag.parent
            time_tag = parent.find('time') if parent else None
            if time_tag:
                date_str = parse_ru_date(time_tag.get_text(strip=True))
            else:
                date_str = datetime.now(pytz.timezone('Europe/Moscow')).strftime("%d.%m.%Y %H:%M")

            yield href, title, date_str
    except Exception as e:
        print(f"Error: {e}")


def get_resume(link):
    ua = fake_useragent.UserAgent()
    data = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, "lxml")

    # Дата из meta
    pub_date = link[2]
    try:
        meta = soup.find('meta', property='article:published_time')
        if meta and meta.get('content'):
            dt = datetime.fromisoformat(meta['content'])
            pub_date = dt.strftime("%d.%m.%Y %H:%M")
    except:
        pass

    try:
        text = ''
        article = soup.find('div', class_='article__content')
        if article:
            for p in article.find_all('p'):
                t = p.get_text(strip=True)
                if t:
                    text += t + '\n'

        if not text.strip():
            text = None
    except:
        text = None

    resume = {
        "caption": link[1],
        "text": text if text else None,
        "loadDate": link[2],
        "pubDate": pub_date,
        "source": 89,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_tsargrad.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
