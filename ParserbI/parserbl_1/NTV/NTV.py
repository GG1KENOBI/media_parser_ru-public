import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://www.ntv.ru/novosti/'
    data = requests.get(url, headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, 'lxml')
    msk = pytz.timezone('Europe/Moscow')
    today = datetime.now(msk)

    try:
        for card in soup.find_all('div', class_='list-card'):
            a_tag = card.find('a', class_='router-ui')
            title_tag = card.find('p', class_='list-card__title')
            time_tag = card.find('p', class_='list-card__time')

            if not a_tag or not title_tag:
                continue

            href = a_tag.get('href', '')
            if not href or '/novosti/' not in href:
                continue
            if not href.startswith('http'):
                href = 'https://www.ntv.ru' + href

            title = title_tag.get_text(strip=True)
            time_str = time_tag.get_text(strip=True) if time_tag else '00:00'
            formatted_date = today.strftime(f"%d.%m.%Y {time_str}")

            yield href, title, formatted_date
    except Exception as e:
        print(f"Error: {e}")


def get_resume(link):
    ua = fake_useragent.UserAgent()
    data = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, "lxml")
    try:
        text = ''
        for p in soup.find_all('p', class_='text'):
            t = p.get_text(strip=True)
            if t and len(t) > 20:
                text += t + '\n'

        if not text.strip():
            article = soup.find('div', class_='page-text')
            if not article:
                article = soup.find('div', class_='article__text')
            if article:
                text = article.get_text(strip=True, separator=' ')

        if not text or not text.strip():
            text = None
    except:
        text = None

    resume = {
        "caption": link[1],
        "text": text,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 81,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_ntv.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
