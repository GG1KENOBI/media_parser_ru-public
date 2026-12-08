import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz
import re


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://svpressa.ru/all/news/'
    headers = {"user-agent": ua.random}
    data = requests.get(url, headers=headers, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, 'lxml')
    msk = pytz.timezone('Europe/Moscow')
    today = datetime.now(msk)

    try:
        for a_tag in soup.select('a[href*="/news/"]'):
            href = a_tag.get('href', '')
            title = a_tag.get_text(strip=True)
            if not title or len(title) < 10 or not re.search(r'/news/\d+', href):
                continue
            if not href.startswith('http'):
                href = 'https://svpressa.ru' + href
            # Remove query string
            href = href.split('?')[0]
            formatted_date = today.strftime("%d.%m.%Y %H:%M")
            yield href, title, formatted_date
    except Exception as e:
        print(f"Error: {e}")


def get_resume(link):
    ua = fake_useragent.UserAgent()
    data = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, "lxml")

    # Дата из тега time
    pub_date = link[2]
    try:
        time_tag = soup.find('time')
        if time_tag and time_tag.get('datetime'):
            dt = datetime.fromisoformat(time_tag['datetime'])
            pub_date = dt.strftime("%d.%m.%Y %H:%M")
    except:
        pass

    try:
        text = ''
        article = soup.find('div', class_='b-text__content')
        if not article:
            article = soup.find('div', class_='b-text__block')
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
        "source": 88,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_svpress.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
