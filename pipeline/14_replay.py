"""順位表の全区間について、「再現」の窓で使う 10 m ごとの値を計算する。

実行: pipeline/run_replay.sh gunma（未舗装を含める計算と、15_replay_pack.py までまとめて行う）
      .venv/bin/python pipeline/14_replay.py difficulty のように見出しを付けると、その順位表の分だけを計算する
前提: 04_segments.py、09_difficulty.py のあと
出力: data/work/<県>/replay/<順位表の見出し>_<県の中の順位>.json（見出しが空のときは base、走りにくさは difficulty）
      { lon, lat: 10 m ごとの点（緯度経度、小数 5 桁）, v: 仮定した速さ [km/h], a: 横加速度 [m/s²]（左カーブがプラス）,
        s: 橋・トンネルの点の範囲 [[始め, 終わり], …] }

値は waveform.line_waveform（順位の計算と同じ、速さの決め方・カーブ手前の減速）で、区間の線だけを計算し直したもの。
区間の前後の道は入れていないので、区間の端の速さは順位の計算と少し違うことがある。標高は入れない（画面が地理院タイルを直接読む）。
走りにくさの区間は、「狭い道は遅めに走る」の速さで計算する（09_difficulty.py と同じ）。
"""

import importlib
import json
import sys

import geopandas as gpd
import numpy as np
import shapely

from config import EPSG, KEY, OUT, UNPAVED, VARIANT, WORK

g = importlib.import_module("geometry")
wave = importlib.import_module("waveform")
DEST = WORK / "replay"


def tables():
    """計算する順位表の（見出し、ファイル、狭い道は遅めに走るか）"""
    out = [(VARIANT or "base", f"segments{VARIANT}.geojson", False), (f"_lane{VARIANT}", f"segments_lane{VARIANT}.geojson", True)]
    # 走りにくさは、県ごとに 1 回だけ計算してある（未舗装の道があれば、含めた計算）。同じ条件のときにだけ計算する
    info = OUT / "difficulty.json"
    if info.exists() and json.loads(info.read_text(encoding="utf-8"))["unpaved_included"] == UNPAVED:
        out.append(("difficulty", "segments_difficulty.geojson", True))
    only = sys.argv[1:]
    return [t for t in out if (not only or t[0] in only) and (OUT / t[1]).exists()]


def runs(flags):
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        if not f and start is not None:
            out.append([start, i - 1])
            start = None
    return out


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    todo = tables()
    if not todo:
        print(f"{KEY}{VARIANT}: 計算する順位表がない")
        return
    roads = gpd.read_file(WORK / "roads.gpkg").to_crs(EPSG)
    structure = roads[((roads.tunnel.notna()) & (roads.tunnel != "no")) | ((roads.bridge.notna()) & (roads.bridge != "no"))]
    tree = shapely.STRtree(structure.geometry.buffer(12).to_numpy()) if len(structure) else None
    contexts = {}
    written = 0
    for key, file, lane in todo:
        segments = gpd.read_file(OUT / file)
        if not len(segments):
            continue
        segments = segments.to_crs(EPSG)
        if lane not in contexts:
            contexts[lane] = wave.load_context(lane=lane)
        for row in segments.itertuples():
            line = shapely.line_merge(row.geometry) if row.geometry.geom_type == "MultiLineString" else row.geometry
            if line.geom_type == "MultiLineString":  # つながらない線は、いちばん長い部分だけ
                line = max(line.geoms, key=lambda x: x.length)
            w = wave.line_waveform(line, contexts[lane], lane=lane)
            if w is None:
                continue
            kappa = g.signed_curvature(g.smooth(w.raw))
            kappa[w.masked] = 0.0
            pts = shapely.points(w.raw)
            struct = np.zeros(len(w.raw), dtype=bool)
            if tree is not None:
                struct[np.unique(tree.query(pts, predicate="within")[0])] = True
            ll = gpd.GeoSeries(pts, crs=EPSG).to_crs(4326)
            item = {
                "lon": np.round(ll.x.to_numpy(), 5).tolist(), "lat": np.round(ll.y.to_numpy(), 5).tolist(),
                "v": np.round(w.v * 3.6, 1).tolist(), "a": np.round(w.v ** 2 * kappa, 2).tolist(), "s": runs(struct),
            }
            (DEST / f"{key}_{int(row.rank)}.json").write_text(json.dumps(item, separators=(",", ":")), encoding="utf-8")
            written += 1
    print(f"{KEY}{VARIANT}: {written} 区間を計算しました（{DEST}）")


if __name__ == "__main__":
    main()
