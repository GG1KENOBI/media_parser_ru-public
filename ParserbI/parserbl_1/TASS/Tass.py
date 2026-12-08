import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
import re
from datetime import datetime
import pytz

def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://tass.ru/rss/v2.xml'
    data = requests.get(url, headers={"user-agent": ua.random})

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
    ua = fake_useragent.UserAgent()
    data = requests.get(url=link[0], headers={"user-agent": ua.random})

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, "lxml")
    try:
        text = soup.find('article').get_text(strip=True, separator=' ')
    except:
        text_containers = [
            soup.find('article'),
            soup.find('div', class_='text-content'),
            soup.find('div', class_='text-block'),
            soup.find('div', class_='article__text'),
            soup.find('div', class_='article-text')
        ]
        text = ''
        for container in text_containers:
            if container:
                for element in container.descendants:
                    if element.name == 'script':
                        continue
                    if isinstance(element, str):
                        text += element.strip() + ' '

                text = ' '.join(text.split())

    resume = {
        "caption": link[1],
        "text": text,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 80,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
        with open('data_tass.json', "w", encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)