import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz


def get_links():
    """Парсинг RSS-ленты Комсомольской Правды."""
    ua = fake_useragent.UserAgent()
    url = 'https://www.kp.ru/rss/allsections.xml'
    try:
        data = requests.get(url, headers={"user-agent": ua.random}, timeout=15)
        if data.status_code != 200:
            return
    except Exception as e:
        print(f"Error fetching RSS: {e}")
        return

    soup = BeautifulSoup(data.content, 'xml')
    try:
        for item in soup.find_all("item"):
            link_tag = item.find("link")
            title_tag = item.find("title")
            pub_date_tag = item.find("pubDate")
            if not link_tag or not title_tag:
                continue
            link = link_tag.text.strip()
            title = title_tag.text.strip()
            pub_date = pub_date_tag.text.strip() if pub_date_tag else ""
            try:
                date_obj = datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %Z")
                formatted_date = date_obj.strftime("%d.%m.%Y %H:%M")
            except Exception:
                try:
                    date_obj = datetime.strptime(pub_date, "%a, %d %b %Y %H:%M:%S %z")
                    formatted_date = date_obj.astimezone(pytz.timezone('Europe/Moscow')).strftime("%d.%m.%Y %H:%M")
                except Exception:
                    formatted_date = datetime.now().strftime("%d.%m.%Y %H:%M")
            yield link, title, formatted_date
    except Exception as e:
        print(f"Error parsing RSS: {e}")


def get_resume(link):
    """Извлечение текста статьи Комсомольской Правды."""
    ua = fake_useragent.UserAgent()
    try:
        data = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=15)
        if data.status_code != 200:
            return None
    except Exception:
        return None

    soup = BeautifulSoup(data.content, "html.parser")
    text = None
    try:
        # КП использует styled-components, текст в <p> тегах
        paragraphs = [p.get_text(strip=True) for p in soup.find_all('p') if len(p.get_text(strip=True)) > 30]
        if paragraphs:
            text = '\n'.join(paragraphs)
        if not text:
            # Fallback: og:description
            og = soup.find('meta', property='og:description')
            if og and og.get('content'):
                text = og['content']
    except Exception:
        text = None

    return {
        "caption": link[1],
        "text": text if text else None,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 39,
        "url": link[0],
    }


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_kp.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
