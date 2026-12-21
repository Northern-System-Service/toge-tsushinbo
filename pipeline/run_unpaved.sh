#!/bin/bash
# 1つの都道府県について、未舗装と記録された道も含めた計算を作る（run_prefecture.sh のあと）。
# 使い方: pipeline/run_unpaved.sh hokkaido   （記録は data/work/log_unpaved_<県>.txt）
# 未舗装と記録された道がない都道府県では、何も作らない。
cd "$(dirname "$0")/.."
export PREF="$1" UNPAVED=1
LOG="data/work/log_unpaved_$PREF.txt"
: > "$LOG"
for step in 02_merge 03_index 04_segments 05_width 07_tiles; do
  start=$(date +%s)
  echo "=== $step" >> "$LOG"
  .venv/bin/python "pipeline/$step.py" >> "$LOG" 2>&1
  code=$?
  if [ $code -eq 3 ]; then echo "対象なし: $PREF（未舗装と記録された道がない）"; exit 0; fi
  if [ $code -ne 0 ]; then echo "失敗: $PREF $step（$LOG を見てください）"; exit 1; fi
  echo "--- $step: $(( $(date +%s) - start )) 秒" >> "$LOG"
done
echo "完了: $PREF"
