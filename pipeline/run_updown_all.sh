#!/bin/bash
# 全都道府県で、アップダウンの指数（12_updown.py）を計算する。引数で飛ばす県を渡せる（計算済みの県）。
# 使い方: pipeline/run_updown_all.sh gunma   （記録は data/work/log_updown_all.txt）
cd "$(dirname "$0")/.."
LOG="data/work/log_updown_all.txt"
: > "$LOG"
SKIP=" $* "
KEYS=$(.venv/bin/python -c "import os; os.environ['PREF']='gunma'; import sys; sys.path.insert(0, 'pipeline'); from config import PREFECTURES; print(' '.join(PREFECTURES))")
for key in $KEYS; do
  case "$SKIP" in *" $key "*) continue ;; esac
  [ -f "data/out/$key/segments.geojson" ] || { echo "飛ばす: $key" >> "$LOG"; continue; }
  start=$(date +%s)
  PREF="$key" .venv/bin/python pipeline/12_updown.py >> "$LOG" 2>&1 || echo "失敗: $key" >> "$LOG"
  echo "--- $key: $(( $(date +%s) - start )) 秒" >> "$LOG"
done
echo "すべて終わりました" >> "$LOG"
