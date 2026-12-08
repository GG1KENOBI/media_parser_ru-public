import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
import re


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://newsnovosti.ru/mejdunarodnaja-jizn-novosti/'
    data = requests.get(url, headers={"user-agent": ua.random})

    if data.status_code != 200:
        return
    date_pattern = r'\d{2}\.\d{2}\.\d{4}'
    time_pattern = r'\d{2}:\d{2}'
    soup = BeautifulSoup(data.content, 'html.parser')
    try:
        for item in soup.find_all('li', class_='feed-item'):
            link = item.find('a')['href']
            title = item.find('a').text
            # Находим дату новости
            date = item.find('span', class_='feed-date').text
            date_match = re.search(date_pattern, date)
            time_match = re.search(time_pattern, date)
            correct_date = date_match.group() + " " + time_match.group()
            yield link, title, correct_date
    except Exception as e:
        print(f"Error: {e}")


def get_resume(link):
    ua = fake_useragent.UserAgent()
    data = requests.get(url=link[0], headers={"user-agent": ua.random})

    if data.status_code != 200:
        return

    soup = BeautifulSoup(data.content, "lxml")

    try:
        # Пытаемся найти текст статьи по классу topic-body__content
        text = ''
        for p in soup.find('div', class_='article-body').find_all(
                'p'):
            text += p.get_text(strip=True) + '\n'
    except:
        text = None
    try:
        # Пытаемся найти текст статьи по классу topic-body__content
        header = soup.find('h1', class_='article-title').get_text()
    except:
        header = None

    resume = {
        "caption": link[1],
        "text": text,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 78,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
        with open('data_mejlife.json', "w", encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
