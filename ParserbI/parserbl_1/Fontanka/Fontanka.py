import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz
import re


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://www.fontanka.ru/24hours/'
    data = requests.get(url, headers={"user-agent": ua.random}, timeout=10)

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, 'lxml')
    msk = pytz.timezone('Europe/Moscow')
    today = datetime.now(msk)
    seen = set()

    try:
        for a_tag in soup.find_all('a', href=re.compile(r'fontanka\.ru/\d{4}/\d{2}/\d{2}/\d+')):
            href = a_tag.get('href', '')
            if href in seen:
                continue
            seen.add(href)

            title = a_tag.get_text(strip=True)
            if not title or len(title) < 10:
                continue

            # Извлекаем дату из URL формата /YYYY/MM/DD/
            m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', href)
            if m:
                formatted_date = f"{m.group(3)}.{m.group(2)}.{m.group(1)} {today.strftime('%H:%M')}"
            else:
                formatted_date = today.strftime("%d.%m.%Y %H:%M")

            if not href.startswith('http'):
                href = 'https://www.fontanka.ru' + href

            yield href, title, formatted_date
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
        # CSS-классы Fontanka содержат хеши, ищем по префиксу
        article = soup.find('div', class_=re.compile(r'^articleContent'))
        if not article:
            article = soup.find('div', class_='article-body')
        if article:
            for p in article.find_all('p'):
                t = p.get_text(strip=True)
                if t:
                    text += t + '\n'

        # Fallback: ищем блоки текста
        if not text.strip():
            for div in soup.find_all('div', class_=re.compile(r'uiArticleBlockText')):
                t = div.get_text(strip=True)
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
        "source": 83,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_fontanka.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
