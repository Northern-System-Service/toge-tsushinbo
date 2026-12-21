#!/bin/bash
# 1つの都道府県について、再現の窓で使う値を作る（run_prefecture.sh、run_unpaved.sh、run_difficulty.sh のあと）。
# 使い方: pipeline/run_replay.sh gunma   （記録は data/work/log_replay_<県>.txt）
cd "$(dirname "$0")/.."
export PREF="$1"
LOG="data/work/log_replay_$PREF.txt"
{
  .venv/bin/python pipeline/14_replay.py &&
  { [ ! -f "data/work/$PREF/merged_unpaved.gpkg" ] || UNPAVED=1 .venv/bin/python pipeline/14_replay.py; } &&
  .venv/bin/python pipeline/15_replay_pack.py
} > "$LOG" 2>&1 || { echo "失敗: $PREF（$LOG を見てください）"; exit 1; }
echo "完了: $PREF"
