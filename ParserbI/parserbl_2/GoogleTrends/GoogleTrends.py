import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
import re


def get_links():
    ua = fake_useragent.UserAgent()
    url = 'https://newsnovosti.ru/google-trends-novosti/'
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

    resume = {
        "name": link[1],
        "url": link[0],
        "pubDate": link[2],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
        with open('data_googletrends.json', "w", encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
