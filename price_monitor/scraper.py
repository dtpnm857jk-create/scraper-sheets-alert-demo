"""爬蟲模組：遵守 robots.txt、帶明確 User-Agent、請求之間禮貌延遲。"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

RATING_WORDS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


class RobotsDisallowed(RuntimeError):
    """robots.txt 不允許爬取（或無法確認且設定為保守模式）。"""


@dataclass
class Product:
    product_id: str
    title: str
    price: float
    currency: str
    availability: str
    rating: int
    url: str
    scraped_at: str

    def to_row(self) -> dict:
        return asdict(self)


class RobotsChecker:
    """用 urllib.robotparser 讀取並檢查 robots.txt。

    規則：
    - 2xx 且可解析：依規則判斷。
    - 401 / 403：視為全部禁止（與 urllib.robotparser 一致）。
    - 其他 4xx（例如 404 沒有 robots.txt）：視為全部允許（RFC 9309 慣例）。
    - 5xx 或網路錯誤：無法確認 → 依 ``on_error`` 決定，預設 ``deny``（保守）。
    """

    def __init__(self, base_url: str, user_agent: str, session: requests.Session | None = None,
                 on_error: str = "deny", timeout: float = 15):
        parsed = urlparse(base_url)
        self.robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        self.user_agent = user_agent
        self.session = session or requests.Session()
        self.on_error = on_error
        self.timeout = timeout
        self.parser = RobotFileParser()
        self.parser.set_url(self.robots_url)
        self.status: str = "unread"
        self.crawl_delay: float | None = None

    def load(self) -> "RobotsChecker":
        try:
            resp = self.session.get(
                self.robots_url, headers={"User-Agent": self.user_agent}, timeout=self.timeout
            )
        except requests.RequestException as exc:
            self.status = f"error: {exc.__class__.__name__}"
            return self
        code = resp.status_code
        if code in (401, 403):
            self.parser.disallow_all = True
            self.status = f"HTTP {code} (視為全部禁止)"
        elif 400 <= code < 500:
            self.parser.allow_all = True
            self.status = f"HTTP {code} (沒有 robots.txt，視為允許)"
        elif code >= 500:
            self.status = f"HTTP {code} (伺服器錯誤，無法確認)"
        else:
            self.parser.parse(resp.text.splitlines())
            self.status = f"HTTP {code}"
            delay = self.parser.crawl_delay(self.user_agent)
            if delay is None:
                delay = self.parser.crawl_delay("*")
            self.crawl_delay = float(delay) if delay is not None else None
        return self

    def can_fetch(self, url: str) -> bool:
        if self.parser.allow_all or self.parser.disallow_all or self.status.startswith("HTTP 2"):
            return self.parser.can_fetch(self.user_agent, url)
        # 無法確認 robots.txt
        return self.on_error == "allow"


def parse_listing_page(html: str, page_url: str, scraped_at: str) -> list[Product]:
    """解析 books.toscrape.com 的列表頁。"""
    soup = BeautifulSoup(html, "html.parser")
    products: list[Product] = []
    for pod in soup.select("article.product_pod"):
        link = pod.select_one("h3 a")
        if link is None:
            continue
        title = (link.get("title") or link.get_text(strip=True)).strip()
        url = urljoin(page_url, link.get("href", ""))
        m = re.search(r"_(\d+)/index\.html", url)
        product_id = m.group(1) if m else url

        price_el = pod.select_one(".price_color")
        price_text = price_el.get_text(strip=True) if price_el else ""
        pm = re.search(r"([0-9]+(?:\.[0-9]+)?)", price_text.replace(",", ""))
        if not pm:
            log.warning("無法解析價格：%s (%s)", title, price_text)
            continue
        currency = "GBP" if "£" in price_text else price_text[:1]

        avail = pod.select_one(".availability")
        availability = " ".join(avail.get_text().split()) if avail else ""

        rating = 0
        star = pod.select_one("p.star-rating")
        if star:
            for cls in star.get("class", []):
                rating = RATING_WORDS.get(cls, rating)

        products.append(Product(
            product_id=product_id, title=title, price=float(pm.group(1)), currency=currency,
            availability=availability, rating=rating, url=url, scraped_at=scraped_at,
        ))
    return products


def find_next_page(html: str, page_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    nxt = soup.select_one("li.next a")
    return urljoin(page_url, nxt["href"]) if nxt and nxt.get("href") else None


class PoliteScraper:
    def __init__(self, base_url: str, user_agent: str, delay_seconds: float = 1.5,
                 max_pages: int = 3, robots_on_error: str = "deny",
                 session: requests.Session | None = None, sleep=time.sleep):
        self.base_url = base_url
        self.user_agent = user_agent
        self.delay_seconds = delay_seconds
        self.max_pages = max_pages
        self.session = session or requests.Session()
        self.sleep = sleep
        self.robots = RobotsChecker(base_url, user_agent, self.session, robots_on_error)
        self._last_request: float | None = None

    def _throttle(self) -> None:
        delay = max(self.delay_seconds, self.robots.crawl_delay or 0)
        if self._last_request is not None:
            wait = delay - (time.monotonic() - self._last_request)
            if wait > 0:
                self.sleep(wait)
        self._last_request = time.monotonic()

    def fetch(self, url: str) -> str:
        if not self.robots.can_fetch(url):
            raise RobotsDisallowed(f"robots.txt 不允許爬取：{url}")
        self._throttle()
        resp = self.session.get(url, headers={"User-Agent": self.user_agent}, timeout=20)
        resp.raise_for_status()
        # books.toscrape.com 沒有宣告 charset，實際內容為 UTF-8
        if "charset" not in resp.headers.get("Content-Type", "").lower():
            resp.encoding = "utf-8"
        return resp.text

    def scrape(self) -> list[Product]:
        self.robots.load()
        log.info("robots.txt %s → %s", self.robots.robots_url, self.robots.status)
        scraped_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        url: str | None = self.base_url
        products: list[Product] = []
        pages = 0
        while url and pages < self.max_pages:
            html = self.fetch(url)
            batch = parse_listing_page(html, url, scraped_at)
            log.info("第 %d 頁：%s → %d 筆", pages + 1, url, len(batch))
            products.extend(batch)
            pages += 1
            url = find_next_page(html, url)
        unique: dict[str, Product] = {}
        for p in products:
            unique.setdefault(p.product_id, p)
        return list(unique.values())
