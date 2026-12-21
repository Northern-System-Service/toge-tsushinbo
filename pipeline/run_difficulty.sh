#!/bin/bash
# 1つの都道府県について、走りにくさのランクと順位表を作る（run_prefecture.sh のあと。run_unpaved.sh もしてあれば、そのあと）。
# 使い方: pipeline/run_difficulty.sh gunma   （記録は data/work/log_difficulty_<県>.txt）
# 未舗装を含める計算（run_unpaved.sh）がある県では、未舗装と記録された道も含めて計算する。
cd "$(dirname "$0")/.."
export PREF="$1"
if [ -f "data/work/$PREF/merged_unpaved.gpkg" ]; then export UNPAVED=1; fi
.venv/bin/python pipeline/09_difficulty.py > "data/work/log_difficulty_$PREF.txt" 2>&1 || { echo "失敗: $PREF（data/work/log_difficulty_$PREF.txt を見てください）"; exit 1; }
echo "完了: $PREF"
