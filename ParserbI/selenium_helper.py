from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import os


def create_driver(headless=True):
    """Создаёт и возвращает Chrome WebDriver."""
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/120.0.0.0 Safari/537.36")

    # 1) Попытка найти chromedriver в локальной папке (Windows)
    chromedriver_path = os.path.join(os.path.dirname(__file__),
                                     "chromedriver-win64", "chromedriver.exe")
    if os.name == 'nt' and os.path.exists(chromedriver_path):
        service = Service(chromedriver_path)
        driver = webdriver.Chrome(service=service, options=options)
    else:
        # 2) Попытка через webdriver-manager
        try:
            from webdriver_manager.chrome import ChromeDriverManager
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=options)
        except Exception:
            # 3) Пусть selenium сам найдёт chromedriver в PATH
            driver = webdriver.Chrome(options=options)

    driver.set_page_load_timeout(30)
    return driver


def get_page_source(url, wait_selector=None, wait_timeout=10):
    """Загружает страницу через Selenium и возвращает HTML-код.

    Args:
        url: URL страницы
        wait_selector: CSS-селектор элемента, который нужно дождаться
        wait_timeout: таймаут ожидания в секундах
    Returns:
        HTML-код страницы (str) или None при ошибке
    """
    driver = create_driver()
    try:
        driver.get(url)
        if wait_selector:
            WebDriverWait(driver, wait_timeout).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, wait_selector))
            )
        return driver.page_source
    except Exception as e:
        print(f"Selenium error for {url}: {e}")
        return None
    finally:
        driver.quit()
