"""地図に渡す 500 m の区切りの線を、ベクトルタイル（PMTiles）にする。

実行: PREF=gunma .venv/bin/python pipeline/07_tiles.py（05_width.py のあと。未舗装を含める計算があれば、その分も作る）
      PREF=national .venv/bin/python pipeline/07_tiles.py（06_catalog.py のあと。全国の表示に使う線）
出力: data/out/<県>/roads.pmtiles（と roads_unpaved.pmtiles）、data/out/national_roads.pmtiles（と national_roads_unpaved.pmtiles）

GeoJSON のままだと 1 県で 13〜70 MB あり、開くのに時間がかかる。タイルにすると、見ている範囲と縮尺の分だけを読むので、軽くなる。
道の幅の区分（width.json の pieces）は、線の属性（w）として入れる。
"""

import json
import os
import sys

import geopandas as gpd
import pyogrio

TARGET = os.environ.get("PREF", "gunma")
if TARGET == "national":  # config.py は都道府県の名前しか受け付けないので、読み込む間だけ置き換える
    os.environ["PREF"] = "gunma"
from config import PREFECTURES, ROOT  # noqa: E402

OUT = ROOT / "data/out"
LAYER = "roads"  # タイルの中のレイヤーの名前（画面の source-layer と合わせる）
MIN_ZOOM, MAX_ZOOM = 5, 13  # これより拡大したときは、画面が MAX_ZOOM のタイルを引き伸ばして描く（1 目盛りは約 1.2 m）
MAX_TILE_BYTES = 2_000_000  # 1 枚のタイルの大きさの上限。超えると、線が間引かれる


def write_tiles(pieces, path):
    """区切りの線を、PMTiles に書き出す。"""
    if path.exists():
        path.unlink()
    pyogrio.write_dataframe(
        pieces, path, driver="PMTiles", layer=LAYER,
        dataset_options={"MINZOOM": MIN_ZOOM, "MAXZOOM": MAX_ZOOM, "MAX_SIZE": MAX_TILE_BYTES, "MAX_FEATURES": 500000, "NAME": LAYER},
    )
    print(f"書き出しました: {path}（{len(pieces)} 個、{path.stat().st_size / 1e6:.1f} MB）")


def prefecture(key):
    for variant in ("", "_unpaved"):
        source = OUT / key / f"roads{variant}.geojson"
        if not source.exists():
            continue
        pieces = gpd.read_file(source)
        width = OUT / key / f"width{variant}.json"
        codes = json.loads(width.read_text(encoding="utf-8"))["pieces"] if width.exists() else None
        pieces["w"] = codes if codes is not None and len(codes) == len(pieces) else 0
        pieces["id"] = range(len(pieces))  # GeoJSON の並び順（幅の区分や、もとの線と突き合わせるとき用）
        write_tiles(pieces, OUT / key / f"roads{variant}.pmtiles")


def national():
    for variant in ("", "_unpaved"):
        source = OUT / f"national_roads{variant}.geojson"
        if source.exists():
            write_tiles(gpd.read_file(source), OUT / f"national_roads{variant}.pmtiles")


if __name__ == "__main__":
    key = TARGET
    if key == "national":
        national()
    elif key in PREFECTURES:
        prefecture(key)
    else:
        sys.exit(f"PREF={key} は未登録です")
