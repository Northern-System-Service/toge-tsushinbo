#!/bin/bash
# 1つの都道府県について、抜き出しから順位表、道の幅までを順に実行する。
# 使い方: pipeline/run_prefecture.sh gunma   （記録は data/work/log_run_<県>.txt）
set -e
cd "$(dirname "$0")/.."
export PREF="$1"
LOG="data/work/log_run_$PREF.txt"
: > "$LOG"
for step in 01_extract 01b_places 02_merge 03_index 04_segments 05_width 07_tiles; do
  start=$(date +%s)
  echo "=== $step" >> "$LOG"
  .venv/bin/python "pipeline/$step.py" >> "$LOG" 2>&1 || { echo "失敗: $PREF $step（$LOG を見てください）"; exit 1; }
  echo "--- $step: $(( $(date +%s) - start )) 秒" >> "$LOG"
done
echo "完了: $PREF"
