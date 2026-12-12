"""設定載入：優先讀環境變數，其次讀專案根目錄的 .env（若安裝了 python-dotenv）。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv 是選用套件
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_USER_AGENT = (
    "ScraperSheetsAlertDemo/1.0 (+public demo; respects robots.txt; contact: see repository)"
)


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _resolve(path: str) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else PROJECT_ROOT / p


@dataclass
class Settings:
    base_url: str
    max_pages: int
    delay_seconds: float
    user_agent: str
    robots_on_error: str  # "deny"（預設，保守）或 "allow"
    data_dir: Path
    output_dir: Path
    google_credentials: str
    google_sheet_id: str
    google_worksheet: str
    smtp_host: str
    smtp_port: int
    smtp_security: str  # starttls | ssl | none
    smtp_user: str
    smtp_password: str
    email_from: str
    email_to: list[str]
    change_threshold_pct: float

    @property
    def snapshot_path(self) -> Path:
        return self.data_dir / "last_snapshot.csv"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "price_history.csv"

    @property
    def csv_output_path(self) -> Path:
        return self.output_dir / "latest_prices.csv"

    @property
    def sheets_configured(self) -> bool:
        return bool(self.google_credentials and self.google_sheet_id)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.email_from and self.email_to)


def load_settings(env_file: str | None = None) -> Settings:
    if load_dotenv is not None:
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

    to_raw = _get("EMAIL_TO")
    return Settings(
        base_url=_get("TARGET_BASE_URL", "https://books.toscrape.com/").rstrip("/") + "/",
        max_pages=int(_get("MAX_PAGES", "3")),
        delay_seconds=float(_get("REQUEST_DELAY_SECONDS", "1.5")),
        user_agent=_get("USER_AGENT", DEFAULT_USER_AGENT),
        robots_on_error=_get("ROBOTS_ON_ERROR", "deny").lower(),
        data_dir=_resolve(_get("DATA_DIR", "data")),
        output_dir=_resolve(_get("OUTPUT_DIR", "output")),
        google_credentials=_get("GOOGLE_SERVICE_ACCOUNT_FILE"),
        google_sheet_id=_get("GOOGLE_SHEET_ID"),
        google_worksheet=_get("GOOGLE_WORKSHEET", "prices"),
        smtp_host=_get("SMTP_HOST"),
        smtp_port=int(_get("SMTP_PORT", "587")),
        smtp_security=_get("SMTP_SECURITY", "starttls").lower(),
        smtp_user=_get("SMTP_USER"),
        smtp_password=os.environ.get("SMTP_PASSWORD", ""),
        email_from=_get("EMAIL_FROM"),
        email_to=[a.strip() for a in to_raw.split(",") if a.strip()],
        change_threshold_pct=float(_get("CHANGE_THRESHOLD_PCT", "0")),
    )
