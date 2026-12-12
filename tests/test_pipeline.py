"""基本測試：不需要網路、不需要任何憑證。執行：pytest -q"""
from pathlib import Path

import pytest

from price_monitor import notifier
from price_monitor.cli import simulate_changes
from price_monitor.detector import detect_changes
from price_monitor.scraper import RobotsChecker, find_next_page, parse_listing_page
from price_monitor.sheets import CsvWriter, get_writer
from price_monitor.storage import read_snapshot, write_snapshot
from price_monitor.config import load_settings

FIX = Path(__file__).parent / "fixtures" / "books_page1.html"
SAMPLE = Path(__file__).parent.parent / "sample_data"


class FakeResponse:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, status_code=200, text="", error=None):
        self.status_code, self.text, self.error = status_code, text, error
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        if self.error:
            raise self.error
        return FakeResponse(self.status_code, self.text)


def test_parse_listing_page_fixture():
    html = FIX.read_text(encoding="utf-8")
    products = parse_listing_page(html, "https://books.toscrape.com/", "2026-01-01T00:00:00+08:00")
    assert len(products) == 20
    first = products[0]
    assert first.title == "A Light in the Attic"
    assert first.price == pytest.approx(51.77)
    assert first.currency == "GBP"
    assert first.product_id == "1000"
    assert first.rating == 3
    assert first.availability == "In stock"
    assert find_next_page(html, "https://books.toscrape.com/") == "https://books.toscrape.com/catalogue/page-2.html"


def test_robots_rules():
    rules = "User-agent: *\nDisallow: /private/\nCrawl-delay: 2\n"
    rc = RobotsChecker("https://example.com/", "DemoBot/1.0", FakeSession(200, rules)).load()
    assert rc.can_fetch("https://example.com/public/")
    assert not rc.can_fetch("https://example.com/private/x")
    assert rc.crawl_delay == 2

    # 404：沒有 robots.txt → 允許（books.toscrape.com 目前就是這種情況）
    rc = RobotsChecker("https://books.toscrape.com/", "DemoBot/1.0", FakeSession(404)).load()
    assert rc.can_fetch("https://books.toscrape.com/catalogue/page-1.html")

    # 403 → 全部禁止
    rc = RobotsChecker("https://example.com/", "DemoBot/1.0", FakeSession(403)).load()
    assert not rc.can_fetch("https://example.com/")

    # 503 → 無法確認，預設保守禁止；設為 allow 才放行
    rc = RobotsChecker("https://example.com/", "DemoBot/1.0", FakeSession(503)).load()
    assert not rc.can_fetch("https://example.com/")
    rc = RobotsChecker("https://example.com/", "DemoBot/1.0", FakeSession(503), on_error="allow").load()
    assert rc.can_fetch("https://example.com/")


def _row(pid, title, price, avail="In stock"):
    return {"product_id": pid, "title": title, "price": price, "currency": "GBP",
            "availability": avail, "rating": 3, "url": f"https://example.com/{pid}", "scraped_at": ""}


def test_detect_changes():
    prev = [_row("1", "A", 10.0), _row("2", "B", 20.0), _row("3", "C", 30.0), _row("4", "D", 5.0)]
    cur = [_row("1", "A", 8.0), _row("2", "B", 22.0), _row("3", "C", 30.0, "Out of stock"), _row("5", "E", 1.0)]
    changes = detect_changes(prev, cur)
    types = {c.product_id: c.change_type for c in changes}
    assert types == {"1": "price_drop", "2": "price_rise", "3": "availability", "4": "removed", "5": "new"}
    drop = next(c for c in changes if c.product_id == "1")
    assert drop.diff == -2.0 and drop.pct == -20.0


def test_first_run_and_threshold():
    assert detect_changes(None, [_row("1", "A", 10.0)]) == []
    prev = [_row("1", "A", 100.0)]
    assert detect_changes(prev, [_row("1", "A", 101.0)], threshold_pct=5) == []
    assert len(detect_changes(prev, [_row("1", "A", 110.0)], threshold_pct=5)) == 1


def test_sample_data_matches_detector():
    run1 = read_snapshot(SAMPLE / "snapshot_run1.csv")
    run2 = read_snapshot(SAMPLE / "snapshot_run2_simulated.csv")
    changes = detect_changes(run1, run2)
    assert len(changes) == 6
    assert sum(c.change_type == "price_drop" for c in changes) == 3


def test_simulate_changes_is_deterministic():
    rows = [_row(str(i), f"P{i}", 10.0 + i) for i in range(10)]
    a, b = simulate_changes(rows), simulate_changes(rows)
    assert a == b
    assert len(detect_changes(rows, a)) == 6
    assert rows[0]["price"] == 10.0  # 不修改原資料


def test_dry_run_email_saved_not_sent(tmp_path, monkeypatch):
    def boom(*a, **k):  # 確保測試期間不會真的連 SMTP
        raise AssertionError("dry-run 不應該連線 SMTP")
    monkeypatch.setattr(notifier.smtplib, "SMTP", boom)
    monkeypatch.setattr(notifier.smtplib, "SMTP_SSL", boom)
    changes = [c.to_row() for c in detect_changes([_row("1", "A", 10.0)], [_row("1", "A", 9.0)])]
    msg = notifier.build_message(changes, "https://books.toscrape.com/", "", [], simulated=True)
    eml, html_path = notifier.save_dry_run(msg, tmp_path)
    assert eml.exists() and html_path.exists()
    assert "模擬" in html_path.read_text(encoding="utf-8")
    assert msg.get_body(("html",)).get_content_subtype() == "html"


def test_csv_fallback_without_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_FILE", raising=False)
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path))
    s = load_settings(env_file=str(tmp_path / "no.env"))
    w = get_writer(s)
    assert isinstance(w, CsvWriter)
    w.write([_row("1", "A", 10.0)], [])
    assert (tmp_path / "latest_prices.csv").exists()
    assert read_snapshot(tmp_path / "latest_prices.csv")[0]["title"] == "A"


def test_snapshot_roundtrip(tmp_path):
    p = tmp_path / "s.csv"
    write_snapshot(p, [_row("1", "書名, 逗號", 10.5)])
    rows = read_snapshot(p)
    assert rows[0]["price"] == 10.5 and rows[0]["title"] == "書名, 逗號"
    assert read_snapshot(tmp_path / "missing.csv") is None
