import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime
import pytz

def get_links():
    ua = fake_useragent.UserAgent()
    url = 'http://www.vedomosti.ru/newsline/out/rss.xml'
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
    text = ""

    try:
        # Find all <p> elements with the class 'box-paragraph__text'
        paragraphs = soup.find_all('p', class_='box-paragraph__text')
        if paragraphs:
            text = '\n'.join(p.get_text(strip=True) for p in paragraphs)
    except Exception as e:
        print(f"Error parsing the HTML: {e}")
        text = None

    resume = {
        "caption": link[1],
        "text": text,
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