#!/bin/bash
# 計算済みのすべての都道府県で、再現の窓で使う値を作る（run_replay.sh を順に実行する）。
cd "$(dirname "$0")/.."
for path in data/out/*/segments.geojson; do
  pipeline/run_replay.sh "$(basename "$(dirname "$path")")"
done
