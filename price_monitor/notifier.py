"""Email 通知：預設 dry-run（只產生信件檔案、不寄出）；加上 --send 才會透過 SMTP 寄送。"""
from __future__ import annotations

import html
import logging
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

log = logging.getLogger(__name__)

LABELS = {
    "price_drop": "降價",
    "price_rise": "漲價",
    "availability": "庫存狀態改變",
    "new": "新上架",
    "removed": "已下架",
}


def _money(v) -> str:
    return "-" if v is None else f"£{float(v):.2f}"


def _pct(v) -> str:
    return "-" if v is None else f"{float(v):+.2f}%"


def build_subject(changes: list[dict], simulated: bool = False) -> str:
    drops = sum(1 for c in changes if c["change_type"] == "price_drop")
    rises = sum(1 for c in changes if c["change_type"] == "price_rise")
    prefix = "[模擬資料] " if simulated else ""
    return f"{prefix}[價格監控] 發現 {len(changes)} 項變動（降價 {drops}、漲價 {rises}）"


def render_text(changes: list[dict], source: str, generated_at: str, simulated: bool = False) -> str:
    lines = []
    if simulated:
        lines += ["※ 本信件的價格變動為「模擬示範資料」，不是網站真實變動。", ""]
    lines += [f"價格監控通知  產生時間：{generated_at}", f"資料來源：{source}",
              f"共 {len(changes)} 項變動", ""]
    for c in changes:
        label = LABELS.get(c["change_type"], c["change_type"])
        if c["change_type"] == "availability":
            detail = f"{c['old_availability']} → {c['new_availability']}"
        elif c["change_type"] == "new":
            detail = f"價格 {_money(c['new_price'])}"
        elif c["change_type"] == "removed":
            detail = f"上次價格 {_money(c['old_price'])}"
        else:
            detail = (f"{_money(c['old_price'])} → {_money(c['new_price'])}"
                      f"（{float(c['diff']):+.2f}，{_pct(c['pct'])}）")
        lines.append(f"- [{label}] {c['title']}：{detail}")
        if c.get("url"):
            lines.append(f"    {c['url']}")
    lines += ["", "-- 此信由 scraper-sheets-alert-demo 自動產生"]
    return "\n".join(lines) + "\n"


def render_html(changes: list[dict], source: str, generated_at: str, simulated: bool = False) -> str:
    colors = {"price_drop": "#1a7f37", "price_rise": "#cf222e"}
    rows = []
    for c in changes:
        label = LABELS.get(c["change_type"], c["change_type"])
        color = colors.get(c["change_type"], "#57606a")
        title = html.escape(c["title"])
        if c.get("url"):
            title = f'<a href="{html.escape(c["url"])}">{title}</a>'
        if c["change_type"] == "availability":
            note = html.escape(f"{c['old_availability']} → {c['new_availability']}")
        else:
            note = ""
        diff = "-" if c["diff"] is None else f"{float(c['diff']):+.2f}"
        rows.append(
            f'<tr><td style="padding:6px;border-bottom:1px solid #d0d7de;color:{color};'
            f'font-weight:bold;white-space:nowrap">{label}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de">{title}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de;text-align:right">{_money(c["old_price"])}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de;text-align:right">{_money(c["new_price"])}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de;text-align:right;color:{color}">{diff}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de;text-align:right;color:{color}">{_pct(c["pct"])}</td>'
            f'<td style="padding:6px;border-bottom:1px solid #d0d7de">{note}</td></tr>'
        )
    banner = ('<p style="background:#fff8c5;padding:8px;border:1px solid #d4a72c">'
              '※ 本信件的價格變動為「模擬示範資料」，不是網站真實變動。</p>') if simulated else ""
    th = 'style="padding:6px;text-align:left;border-bottom:2px solid #d0d7de;background:#f6f8fa"'
    return f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><title>價格監控通知</title></head>
<body style="font-family:'Noto Sans TC','Microsoft JhengHei',Arial,sans-serif;color:#1f2328">
<h2>價格監控通知</h2>
{banner}
<p>產生時間：{html.escape(generated_at)}<br>資料來源：<a href="{html.escape(source)}">{html.escape(source)}</a><br>
共 <strong>{len(changes)}</strong> 項變動</p>
<table style="border-collapse:collapse;font-size:14px">
<tr><th {th}>類型</th><th {th}>商品</th><th {th}>原價</th><th {th}>新價</th><th {th}>差額</th><th {th}>幅度</th><th {th}>備註</th></tr>
{''.join(rows)}
</table>
<p style="color:#57606a;font-size:12px">此信由 scraper-sheets-alert-demo 自動產生</p>
</body></html>
"""


def build_message(changes: list[dict], source: str, email_from: str, email_to: list[str],
                  simulated: bool = False) -> EmailMessage:
    generated_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    msg = EmailMessage()
    msg["Subject"] = build_subject(changes, simulated)
    msg["From"] = email_from or "monitor@example.com"
    msg["To"] = ", ".join(email_to) if email_to else "owner@example.com"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="example.com")
    msg.set_content(render_text(changes, source, generated_at, simulated))
    msg.add_alternative(render_html(changes, source, generated_at, simulated), subtype="html")
    return msg


def save_dry_run(msg: EmailMessage, out_dir: Path, stem: str = "alert_email") -> tuple[Path, Path]:
    """把信件存成 .eml（完整原始信件）與 .html（方便直接用瀏覽器預覽）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    eml = out_dir / f"{stem}.eml"
    eml.write_bytes(bytes(msg))
    html_part = msg.get_body(preferencelist=("html",))
    html_path = out_dir / f"{stem}.html"
    html_path.write_text(html_part.get_content() if html_part else "", encoding="utf-8")
    txt_part = msg.get_body(preferencelist=("plain",))
    txt_path = out_dir / f"{stem}.txt"
    txt_path.write_text(txt_part.get_content() if txt_part else "", encoding="utf-8")
    return eml, html_path


def send_smtp(msg: EmailMessage, host: str, port: int, user: str, password: str,
              security: str = "starttls", timeout: float = 30) -> None:
    context = ssl.create_default_context()
    if security == "ssl":
        server = smtplib.SMTP_SSL(host, port, context=context, timeout=timeout)
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
    try:
        server.ehlo()
        if security == "starttls":
            server.starttls(context=context)
            server.ehlo()
        if user:
            server.login(user, password)
        server.send_message(msg)
    finally:
        server.quit()
