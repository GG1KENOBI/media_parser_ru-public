import json
import re
from datetime import datetime
from bs4 import BeautifulSoup
import cloudscraper


def _scraper():
    return cloudscraper.create_scraper()


def get_links():
    """Загружает страницу новостей РЕН ТВ через cloudscraper (обход DDoS-Guard)."""
    scraper = _scraper()
    try:
        r = scraper.get('https://ren.tv/news', timeout=15)
        r.raise_for_status()
    except Exception as e:
        print(f"Error fetching news page: {e}")
        return

    soup = BeautifulSoup(r.text, 'html.parser')
    seen = set()
    # Ссылки вида /news/<рубрика>/<id>-<slug>
    pattern = re.compile(r'^/news/[^/]+/\d+-')
    for a_tag in soup.find_all('a', href=True):
        href = a_tag['href']
        if not pattern.match(href):
            continue
        full_url = 'https://ren.tv' + href

        title = a_tag.get_text(strip=True)
        if not title or len(title) < 10:
            continue
        if full_url in seen:
            continue
        seen.add(full_url)

        formatted_date = datetime.now().strftime("%d.%m.%Y %H:%M")
        yield full_url, title, formatted_date


def get_resume(link):
    """Загружает статью РЕН ТВ через cloudscraper."""
    scraper = _scraper()
    try:
        r = scraper.get(link[0], timeout=15)
        r.raise_for_status()
    except Exception as e:
        print(f"Error fetching article: {e}")
        return None

    soup = BeautifulSoup(r.text, 'html.parser')

    # Извлечение даты из meta article:published_time
    pub_date = link[2]
    meta_time = soup.find('meta', attrs={'property': 'article:published_time'})
    if meta_time and meta_time.get('content'):
        try:
            dt = datetime.fromisoformat(meta_time['content'])
            pub_date = dt.strftime("%d.%m.%Y %H:%M")
        except Exception:
            pass

    # Извлечение текста из <article>
    text = None
    article = soup.find('article')
    if article:
        paragraphs = article.find_all('p')
        if paragraphs:
            text = '\n'.join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
        if not text:
            text = article.get_text(strip=True, separator=' ')

    return {
        "caption": link[1],
        "text": text if text else None,
        "loadDate": link[2],
        "pubDate": pub_date,
        "source": 91,
        "url": link[0],
    }


if __name__ == '__main__':
    data = []
    for link in get_links():
        resume = get_resume(link)
        if resume:
            data.append(resume)
    with open('data_rentv.json', "w", encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
