"""輸出模組：寫入 Google 試算表（gspread + 服務帳戶）；沒有憑證時改寫 CSV。"""
from __future__ import annotations

import logging
from pathlib import Path

from .storage import FIELDS, write_snapshot

log = logging.getLogger(__name__)

CHANGE_FIELDS = ["product_id", "title", "change_type", "old_price", "new_price", "diff", "pct",
                 "old_availability", "new_availability", "url"]

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _table(rows: list[dict], fields: list[str]) -> list[list]:
    out: list[list] = [list(fields)]
    for r in rows:
        out.append(["" if r.get(k) is None else r.get(k) for k in fields])
    return out


class CsvWriter:
    """沒有 Google 憑證時的替代輸出：寫到本機 CSV，可用 Excel / Google 試算表直接開啟。"""

    name = "csv"

    def __init__(self, latest_path: Path):
        self.latest_path = latest_path

    def write(self, products: list[dict], changes: list[dict]) -> str:
        write_snapshot(self.latest_path, products)
        changes_path = self.latest_path.with_name("latest_changes.csv")
        import csv
        with changes_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=CHANGE_FIELDS)
            w.writeheader()
            for c in changes:
                w.writerow({k: "" if c.get(k) is None else c.get(k) for k in CHANGE_FIELDS})
        return f"CSV: {self.latest_path}、{changes_path}"


class GoogleSheetsWriter:
    name = "google_sheets"

    def __init__(self, credentials_file: str, sheet_id: str, worksheet: str = "prices"):
        self.credentials_file = credentials_file
        self.sheet_id = sheet_id
        self.worksheet = worksheet

    def _open(self):
        import gspread
        from google.oauth2.service_account import Credentials

        creds = Credentials.from_service_account_file(self.credentials_file, scopes=SCOPES)
        client = gspread.authorize(creds)
        return client.open_by_key(self.sheet_id)

    @staticmethod
    def _worksheet(book, title: str):
        import gspread
        try:
            return book.worksheet(title)
        except gspread.WorksheetNotFound:
            return book.add_worksheet(title=title, rows=1000, cols=20)

    def write(self, products: list[dict], changes: list[dict]) -> str:
        book = self._open()
        ws = self._worksheet(book, self.worksheet)
        ws.clear()
        ws.update(values=_table(products, FIELDS), range_name="A1")
        wc = self._worksheet(book, f"{self.worksheet}_changes")
        wc.clear()
        wc.update(values=_table(changes, CHANGE_FIELDS), range_name="A1")
        return f"Google Sheets: {book.title} / {self.worksheet}, {self.worksheet}_changes"


def get_writer(settings, force_csv: bool = False):
    if not force_csv and settings.sheets_configured:
        cred = Path(settings.google_credentials).expanduser()
        if cred.exists():
            return GoogleSheetsWriter(str(cred), settings.google_sheet_id, settings.google_worksheet)
        log.warning("找不到服務帳戶金鑰檔 %s，改用 CSV 輸出", cred)
    return CsvWriter(settings.csv_output_path)
