"""主流程：爬蟲 → 比對上次快照 → 寫入 Google 試算表（或 CSV）→ Email 通知。

用法：
  python -m price_monitor                 # 預設 dry-run：不寄信，只把信件存到 output/
  python -m price_monitor --send          # 真的透過 SMTP 寄信（需設定 .env）
  python -m price_monitor --simulate-changes  # 示範用：模擬價格變動
"""
from __future__ import annotations

import argparse
import logging
import random
import sys
from pathlib import Path

from .config import load_settings
from .detector import detect_changes
from .notifier import build_message, save_dry_run, send_smtp
from .scraper import PoliteScraper, RobotsDisallowed
from .sheets import get_writer
from .storage import append_history, read_snapshot, write_snapshot

log = logging.getLogger("price_monitor")


def simulate_changes(rows: list[dict], seed: int = 42) -> list[dict]:
    """示範用：在真實爬到的資料上「模擬」價格與庫存變動（不會修改網站）。"""
    rng = random.Random(seed)
    rows = [dict(r) for r in rows]
    if len(rows) < 6:
        return rows
    idx = list(range(len(rows)))
    rng.shuffle(idx)
    for i in idx[:3]:  # 降價 5%–20%
        rows[i]["price"] = round(float(rows[i]["price"]) * (1 - rng.uniform(0.05, 0.20)), 2)
    for i in idx[3:5]:  # 漲價 3%–12%
        rows[i]["price"] = round(float(rows[i]["price"]) * (1 + rng.uniform(0.03, 0.12)), 2)
    rows[idx[5]]["availability"] = "Out of stock"  # 庫存狀態改變
    return rows


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="網站價格監控：爬蟲 → Google 試算表 → Email 通知")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True,
                      help="（預設）不寄信，把通知信存成 output/alert_email.eml/.html/.txt")
    mode.add_argument("--send", action="store_true", help="真的透過 SMTP 寄出通知信")
    p.add_argument("--csv-only", action="store_true", help="即使有 Google 憑證也只輸出 CSV")
    p.add_argument("--max-pages", type=int, help="最多爬幾頁（預設讀 MAX_PAGES 或 3）")
    p.add_argument("--simulate-changes", action="store_true",
                   help="示範用：在本次結果上模擬價格變動（輸出會標示為模擬資料）")
    p.add_argument("--seed", type=int, default=42, help="模擬變動的亂數種子")
    p.add_argument("--baseline", type=Path,
                   help="用指定的 CSV 當作『上一次快照』來比對（不會覆寫 data/last_snapshot.csv 以外的檔案）")
    p.add_argument("--reset", action="store_true", help="刪除上次快照，重新建立基準")
    p.add_argument("--always-notify", action="store_true", help="即使沒有變動也產生通知")
    p.add_argument("--no-history", action="store_true", help="不要附加到 data/price_history.csv")
    p.add_argument("--env-file", help="指定 .env 檔路徑")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    s = load_settings(args.env_file)
    if args.max_pages:
        s.max_pages = args.max_pages
    if args.reset and s.snapshot_path.exists():
        s.snapshot_path.unlink()
        log.info("已刪除上次快照 %s", s.snapshot_path)

    scraper = PoliteScraper(s.base_url, s.user_agent, s.delay_seconds, s.max_pages, s.robots_on_error)
    try:
        products = scraper.scrape()
    except RobotsDisallowed as exc:
        log.error("停止：%s", exc)
        return 2
    if not products:
        log.error("沒有爬到任何商品，停止（不覆寫上次快照）")
        return 1
    current = [p.to_row() for p in products]
    log.info("共取得 %d 筆商品", len(current))

    simulated = False
    if args.simulate_changes:
        current = simulate_changes(current, args.seed)
        simulated = True
        log.warning("已套用『模擬』價格變動（示範資料）")

    previous = read_snapshot(args.baseline) if args.baseline else read_snapshot(s.snapshot_path)
    changes = [c.to_row() for c in detect_changes(previous, current, s.change_threshold_pct)]
    if previous is None:
        log.info("第一次執行：建立基準快照，沒有可比對的資料")
    else:
        log.info("與上次快照比較：%d 項變動", len(changes))
    for c in changes:
        log.info("  %s | %s | %s → %s", c["change_type"], c["title"], c["old_price"], c["new_price"])

    writer = get_writer(s, force_csv=args.csv_only)
    try:
        log.info("寫入 %s", writer.write(current, changes))
    except Exception as exc:  # Google API 失敗時退回 CSV，避免整條流程中斷
        log.error("寫入 %s 失敗：%s；改用 CSV", writer.name, exc)
        from .sheets import CsvWriter
        log.info("寫入 %s", CsvWriter(s.csv_output_path).write(current, changes))

    rc = 0
    if changes or args.always_notify:
        msg = build_message(changes, s.base_url, s.email_from, s.email_to, simulated)
        if args.send:
            if not s.smtp_configured:
                log.error("要寄信需要設定 SMTP_HOST、EMAIL_FROM、EMAIL_TO")
                rc = 3
            else:
                send_smtp(msg, s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, s.smtp_security)
                log.info("已寄出通知信給 %s", ", ".join(s.email_to))
        else:
            eml, html_path = save_dry_run(msg, s.output_dir)
            print("\n===== DRY-RUN：以下通知信『沒有寄出』 =====")
            print(f"Subject: {msg['Subject']}")
            print(msg.get_body(preferencelist=("plain",)).get_content())
            print(f"已存檔：{eml}\n         {html_path}")
    else:
        log.info("沒有變動，不產生通知")

    if simulated:
        sim_path = s.data_dir / "simulated_snapshot.csv"
        write_snapshot(sim_path, current)
        log.info("模擬模式：不覆寫基準快照 %s；模擬結果存到 %s", s.snapshot_path, sim_path)
    else:
        write_snapshot(s.snapshot_path, current)
        if not args.no_history:
            append_history(s.history_path, current)
    return rc


if __name__ == "__main__":
    sys.exit(main())
