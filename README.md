# 網站爬蟲 → Google 試算表 → Email 通知（示範專案）

> 台灣中小企業自動化服務的公開示範：自動監控「競品價格」，價格一有變動就更新 Google 試算表，並寄 Email 通知負責人。
> 示範目標網站是 **Books to Scrape**（<https://books.toscrape.com>），這是專門給爬蟲練習用的公開沙盒網站，頁面上寫著「We love being scraped!」。

## 這個專案做什麼

1. **爬蟲**：讀取目標網站的 `robots.txt` 並遵守規則（使用 Python 內建的 `urllib.robotparser`），帶上清楚的 User-Agent，每次請求之間間隔 1.5 秒（若 robots.txt 有 `Crawl-delay` 則取較大值），抓取商品名稱、價格、庫存狀態、評分。
2. **比對**：把這次結果和上一次快照（`data/last_snapshot.csv`）比較，找出降價、漲價、庫存狀態改變、新上架、已下架的商品。
3. **Google 試算表**：用服務帳戶把最新價格寫入 `prices` 工作表、變動清單寫入 `prices_changes` 工作表。**沒有設定 Google 憑證時，自動改寫成 CSV**（`output/latest_prices.csv`、`output/latest_changes.csv`），所以不用任何帳號也能跑完整流程。
4. **Email 通知**：有變動時產生中文通知信（純文字 + HTML）。**預設是 dry-run**：只把信印在畫面上並存成 `output/alert_email.eml / .html / .txt`，**不會寄出**；加上 `--send` 才會透過 SMTP 寄送。

## 架構

```mermaid
flowchart LR
    A[目標網站<br/>books.toscrape.com] -->|先檢查 robots.txt| B[scraper.py<br/>禮貌爬蟲]
    B --> C[本次商品清單]
    D[(data/last_snapshot.csv<br/>上次快照)] --> E[detector.py<br/>價格變動偵測]
    C --> E
    C --> F{有 Google 憑證?}
    F -->|有| G[sheets.py<br/>Google 試算表]
    F -->|沒有| H[sheets.py<br/>CSV 備援]
    E -->|有變動| I[notifier.py<br/>產生通知信]
    I -->|預設 dry-run| J[output/alert_email.*]
    I -->|--send| K[SMTP<br/>寄給負責人]
    C --> D
```

## 專案結構

```
.
├── price_monitor/
│   ├── __main__.py      # python -m price_monitor
│   ├── cli.py           # 主流程與命令列參數
│   ├── config.py        # 讀取 .env / 環境變數
│   ├── scraper.py       # robots.txt 檢查 + 禮貌爬蟲 + 解析
│   ├── detector.py      # 與上次快照比對
│   ├── storage.py       # CSV 快照讀寫
│   ├── sheets.py        # Google 試算表寫入 + CSV 備援
│   └── notifier.py      # 通知信產生、dry-run 存檔、SMTP 寄送
├── sample_data/         # 實際執行爬蟲產生的示範資料
├── tests/               # pytest 測試（不需網路、不需憑證）
├── scripts/make_sample_data.sh
├── docs/github-actions/price-monitor.yml   # GitHub Actions 排程範例（預設只可手動觸發，需手動複製才會生效）
├── .env.example
├── requirements.txt
└── LICENSE              # MIT
```

## 安裝

需要 Python 3.10 以上。

```bash
git clone <這個 repo 的網址>
cd scraper-sheets-alert-demo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # 選填：要用 Google 試算表或寄信時再填
```

## 執行

```bash
# 第一次：建立基準快照（沒有上次資料可比，不會產生通知）
python -m price_monitor --reset

# 第二次以後：與上次比較。預設 dry-run，不會寄信
python -m price_monitor

# 示範用：在真實爬到的資料上「模擬」價格變動，馬上看到通知信長什麼樣子
python -m price_monitor --simulate-changes

# 強制只用 CSV（即使 .env 有 Google 設定）
python -m price_monitor --csv-only

# 真的寄信（需要先設定 SMTP，見下文）
python -m price_monitor --send
```

其他參數：`--max-pages N`（爬幾頁）、`--baseline 檔案.csv`（指定拿哪個快照來比）、`--always-notify`、`--reset`、`-v`。

執行後的檔案：

| 檔案 | 說明 |
|---|---|
| `data/last_snapshot.csv` | 上次快照，下次比對用 |
| `data/price_history.csv` | 每次執行的歷史紀錄（可做價格走勢） |
| `output/latest_prices.csv` | CSV 備援輸出：最新價格 |
| `output/latest_changes.csv` | CSV 備援輸出：本次變動 |
| `output/alert_email.eml/.html/.txt` | dry-run 產生的通知信 |

## 示範資料（sample_data/）

| 檔案 | 說明 |
|---|---|
| `snapshot_run1.csv` | 第 1 次執行：實際爬取 Books to Scrape 前 3 頁，共 60 筆 |
| `snapshot_run2_simulated.csv` | 第 2 次執行：再次實際爬取，**然後以程式模擬價格變動**（`--simulate-changes`） |
| `price_changes_simulated.csv` | 兩次比對結果：3 筆降價、2 筆漲價、1 筆庫存改變 |
| `alert_email.html` / `.txt` / `.eml` | 由上述變動產生的通知信（dry-run，未寄出） |

> ⚠️ **重要：第 2 次的價格變動是「模擬」的示範資料。** Books to Scrape 的價格是隨機指定且固定不變的，真實連續爬兩次不會有變動。因此第 2 次執行時，程式在真實爬到的資料上隨機調整了幾筆價格、把一筆庫存改成 Out of stock，並用固定亂數種子（42）讓結果可重現。模擬模式不會覆寫基準快照，所以之後再正常執行不會出現「回復原價」的假變動。模擬資料的通知信主旨會加上 `[模擬資料]`，內文也會標示「模擬示範資料」。商品名稱與第 1 次的價格都是真實爬取的結果。

重新產生示範資料：

```bash
bash scripts/make_sample_data.sh
```

## 設定 Google 試算表（服務帳戶）

1. 到 [Google Cloud Console](https://console.cloud.google.com/) 建立一個專案（或選現有專案）。
2. 啟用 **Google Sheets API**（「API 和服務」→「程式庫」→ 搜尋 Google Sheets API → 啟用）。
3. 「API 和服務」→「憑證」→「建立憑證」→「服務帳戶」，建立後進入該服務帳戶 →「金鑰」→「新增金鑰」→ JSON，下載金鑰檔。
4. 把金鑰檔放在 **repo 以外**的位置（或已被 `.gitignore` 排除的位置），**絕對不要提交到 Git**。
5. 複製服務帳戶的 email（格式像 `xxx@專案.iam.gserviceaccount.com`）。
6. 在 Google 雲端硬碟建立一份試算表，按「共用」，把服務帳戶 email 加為「編輯者」。
7. 在 `.env` 填入：
   ```
   GOOGLE_SERVICE_ACCOUNT_FILE=/path/to/service_account.json
   GOOGLE_SHEET_ID=<試算表網址 /d/ 和 /edit 之間的那一段>
   GOOGLE_WORKSHEET=prices
   ```
8. 執行 `python -m price_monitor`，試算表會出現 `prices` 與 `prices_changes` 兩個工作表。

> 服務帳戶本身沒有雲端硬碟空間，所以一定要「把試算表共用給服務帳戶」，否則會出現權限錯誤。寫入失敗時程式會記錄錯誤並自動改用 CSV 輸出。

## 設定 Email（以 Gmail 應用程式密碼為例）

1. Google 帳戶開啟「兩步驟驗證」。
2. 到 <https://myaccount.google.com/apppasswords> 建立一組「應用程式密碼」（16 碼）。
3. 在 `.env` 填入：
   ```
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USER=你的帳號@gmail.com
   SMTP_PASSWORD=16碼應用程式密碼
   EMAIL_FROM=你的帳號@gmail.com
   EMAIL_TO=收件人@example.com
   ```
4. 先用預設 dry-run 確認信件內容，再執行 `python -m price_monitor --send`。

其他郵件服務（例如公司信箱）只要改 `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY`（`starttls`、`ssl` 或 `none`）即可。請使用「應用程式密碼」或專用寄信帳號，不要使用主要登入密碼。

## 排程

**cron（Linux / macOS）**：每天早上 9:00 執行

```cron
0 9 * * * cd /path/to/scraper-sheets-alert-demo && .venv/bin/python -m price_monitor --send >> output/cron.log 2>&1
```

**Windows 工作排程器**：建立基本工作 → 每天 → 啟動程式 `C:\path\.venv\Scripts\python.exe`，引數 `-m price_monitor --send`，開始位置填專案資料夾。

**GitHub Actions**：範例檔放在 [`docs/github-actions/price-monitor.yml`](docs/github-actions/price-monitor.yml)，**repo 內沒有 `.github/workflows/`，所以不會自動執行**。要啟用時，把這個檔案複製到 `.github/workflows/price-monitor.yml` 並提交（需要有 `workflow` 權限的帳號或 token），之後可在 Actions 頁面手動觸發。**預設只保留手動觸發（`workflow_dispatch`），不會自動執行**；要每天自動跑，取消檔案中 `schedule` 的註解。Google 金鑰與 SMTP 設定請放在 repo 的 Secrets，不要寫進程式。若要把上次快照帶到下一次執行，範例使用 Actions cache 保存 `data/`。

建議頻率：價格監控通常每天 1～數次即可，不要高頻爬取。

## 測試

```bash
pytest -q
```

測試涵蓋：頁面解析、robots.txt 各種狀態（允許、禁止、404、403、5xx）、價格變動偵測與門檻、模擬資料、dry-run 不會連線 SMTP、沒有憑證時的 CSV 備援。

## 合法與倫理注意事項

- **robots.txt**：本程式每次執行都會先讀取目標網站的 `robots.txt`；被禁止的路徑不會爬取。robots.txt 回 404（網站沒有提供）時視為允許；回 401/403 時視為全部禁止；遇到 5xx 或網路錯誤無法確認時，預設**不爬**（`ROBOTS_ON_ERROR=deny`）。
  - 2026-12-12 檢查：<https://books.toscrape.com/robots.txt> 回傳 **HTTP 404**（網站沒有 robots.txt），因此視為允許；該站首頁也明確標示為爬蟲練習用的示範網站。
- **服務條款**：robots.txt 允許不代表服務條款允許。實際專案請先閱讀目標網站的使用條款，必要時取得書面同意；優先使用官方 API 或公開資料下載。
- **禮貌爬取**：設定合理延遲、限制頁數、使用可識別的 User-Agent，避免對網站造成負擔。
- **資料用途**：只蒐集公開的商品資訊，不蒐集個人資料、不繞過登入、驗證碼或反爬蟲機制，並遵守個人資料保護法等相關法規。
- **著作權**：爬到的內容（文字、圖片）可能受著作權保護，僅供內部比價分析，不要公開轉載。

## 如何向客戶示範（5 分鐘）

事前準備：`pip install -r requirements-dev.txt`，執行 `python -m price_monitor --reset` 建立基準；打開 `sample_data/alert_email.html` 備用（現場網路不通時使用）。

| 時間 | 步驟 | 說明話術（參考） |
|---|---|---|
| 0:00–0:30 | **痛點** | 「很多店家每天要人工打開競品網站抄價格，花時間又容易漏掉。這套系統會自動幫您盯價格。」 |
| 0:30–1:00 | **說明資料來源** | 打開 Books to Scrape 首頁，指出這是公開的爬蟲練習網站；說明系統會先檢查 robots.txt、控制爬取速度。 |
| 1:00–2:00 | **第 1 次執行** | 執行 `python -m price_monitor --reset`，展示 log 中的 robots.txt 檢查與每頁筆數；打開 `output/latest_prices.csv`（或 Google 試算表）給客戶看整理好的價格表。 |
| 2:00–3:30 | **價格變動 → 通知** | 執行 `python -m price_monitor --simulate-changes`（說明這是模擬競品調價），展示列出的降價／漲價／庫存變化，打開 `output/alert_email.html` 看通知信樣式。 |
| 3:30–4:15 | **試算表與歷史** | 展示 Google 試算表的 `prices`、`prices_changes`（沒有憑證時展示 CSV），以及 `data/price_history.csv` 可做價格走勢。 |
| 4:15–5:00 | **導入方式** | 「可以改成您關注的競品網站或自家商品清單，每天定時執行，有變動才通知；也能改成 LINE 通知。設定一次之後就不用人工盯。」說明報價範圍與下一步。 |

## 可以客製的方向

- 換成客戶指定的公開網站（需先確認 robots.txt 與服務條款，並調整解析規則）
- 通知改為 LINE Messaging API、Slack、Telegram
- 加入價格門檻（例如降價超過 10% 才通知）、多個競品網站比價
- 價格走勢圖、每週摘要報表

## 授權

[MIT](LICENSE)
