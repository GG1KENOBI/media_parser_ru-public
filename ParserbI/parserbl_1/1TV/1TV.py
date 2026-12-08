import requests
from bs4 import BeautifulSoup
import fake_useragent
import json
from datetime import datetime, timedelta
import pytz

# ПРИМЕЧАНИЕ: 1tv.ru - полностью SPA (Next.js), контент рендерится на клиенте.
# Этот парсер использует sitemap для получения свежих URL
# и og:meta для извлечения заголовков.
# Для полного извлечения текста требуется Selenium.


def get_links():
    ua = fake_useragent.UserAgent()
    headers = {"user-agent": ua.random}
    msk = pytz.timezone('Europe/Moscow')
    now = datetime.now(msk)

    # Пробуем текущий и прошлый год в sitemap
    for year in [now.year, now.year - 1]:
        url = f'https://www.1tv.ru/sitemap-news-{year}.xml'
        try:
            data = requests.get(url, headers=headers, timeout=15)
            if data.status_code != 200:
                continue

            soup = BeautifulSoup(data.content, 'xml')
            urls = soup.find_all('url')
            if not urls:
                continue

            # Берем последние 50 (наиболее свежие)
            count = 0
            for item in reversed(urls):
                if count >= 50:
                    break
                loc = item.find('loc')
                lastmod = item.find('lastmod')
                if not loc:
                    continue
                link = loc.text.strip()
                if '/news/' not in link:
                    continue

                # Дата из lastmod
                if lastmod and lastmod.text:
                    try:
                        dt = datetime.fromisoformat(lastmod.text.strip())
                        formatted_date = dt.strftime("%d.%m.%Y %H:%M")
                    except:
                        formatted_date = now.strftime("%d.%m.%Y %H:%M")
                else:
                    formatted_date = now.strftime("%d.%m.%Y %H:%M")

                # Заголовок из URL (slug)
                slug = link.rstrip('/').split('/')[-1]
                parts = slug.split('-', 1)
                title = parts[1].replace('_', ' ') if len(parts) > 1 else slug.replace('_', ' ')

                count += 1
                yield link, title, formatted_date

            if count > 0:
                return  # Нашли данные, выходим
        except Exception as e:
            print(f"Error loading sitemap: {e}")
            continue


def get_resume(link):
    ua = fake_useragent.UserAgent()
    try:
        data = requests.get(url=link[0], headers={"user-agent": ua.random}, timeout=10)
    except:
        return None

    if data.status_code != 200:
        return None

    soup = BeautifulSoup(data.content, "lxml")

    # Заголовок из og:title
    caption = link[1]
    og_title = soup.find('meta', property='og:title')
    if og_title and og_title.get('content'):
        title_text = og_title['content'].strip()
        if title_text and title_text != 'Первый канал онлайн':
            caption = title_text

    # Текст из og:description (основной контент JS-рендерится)
    text = None
    og_desc = soup.find('meta', property='og:description')
    if og_desc and og_desc.get('content'):
        desc = og_desc['content'].strip()
        if len(desc) > 30:
            text = desc

    resume = {
        "caption": caption,
        "text": text,
        "loadDate": link[2],
        "pubDate": link[2],
        "source": 82,
        "url": link[0],
    }
    return resume


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_1tv.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
