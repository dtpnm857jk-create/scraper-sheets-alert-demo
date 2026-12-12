#!/usr/bin/env bash
# 重新產生 sample_data/：第 1 次真實爬取；第 2 次真實爬取後「模擬」價格變動（示範用）。
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
rm -rf data output
"$PY" -m price_monitor --reset
cp data/last_snapshot.csv sample_data/snapshot_run1.csv
"$PY" -m price_monitor --simulate-changes
cp data/simulated_snapshot.csv sample_data/snapshot_run2_simulated.csv
cp output/latest_changes.csv sample_data/price_changes_simulated.csv
cp output/alert_email.eml output/alert_email.html output/alert_email.txt sample_data/
echo "sample_data/ 已更新"
