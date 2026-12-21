"""つないだ線を短い区切りに分け、区切りごとに酔いやすさの指数を付ける。

実行: .venv/bin/python pipeline/03_index.py
入力: data/work/<県>/merged.gpkg、roads.gpkg
出力: data/out/<県>/roads.geojsonl、roads.geojson（緯度経度、1行に1つの区切り）

区切りの指数は、その区切りを中心とした WINDOW_M の範囲の波形から計算する。
"""

import geopandas as gpd
import numpy as np
import shapely

import geometry as g
from waveform import DT, JUNCTION_RADIUS_M, LANE_MODE, OUT, STEP, UNPAVED, VARIANT, WORK, line_waveform, load_context

PIECE_M = 500.0  # 地図に描く区切りの長さ [m]
WINDOW_M = 2000.0  # 指数を計算する範囲の長さ [m]
MAP_COLUMNS = ["ref", "road_class", "highway", "dose", "dose5", "speed", "a_max", "tagged", "limit", "dose_lane", "speed_lane", "one_lane", "geometry"]  # 地図用のデータに入れる列
UNIFORM_KMH = 60.0  # 制限速度の記録を使わない場合の、一律の上限の速度
# 順位表（04_segments.py）と同じ物差しの値（dose5）: 5 分間走り続けたときの揺れの強さ。窓の長さとずらす幅は 04_segments.py と同じ
WINDOW_S = 300.0
STRIDE_S = 60.0


def window_doses(w):
    """5 分の窓ごとの (開始時刻, 終了時刻, 揺れの強さ)。04_segments.py の window_scores（dose）と同じ計算。
    走り抜けるのに 5 分かからない線は、窓を取れないので、空を返す（順位表にも入らない）。"""
    total = w.t[-1] if len(w.t) else 0.0
    if total < WINDOW_S:
        return []
    starts = list(np.arange(0.0, total - WINDOW_S + 1e-9, STRIDE_S))
    if total - WINDOW_S - starts[-1] > 1.0:
        starts.append(total - WINDOW_S)
    rows = []
    for start in starts:
        span = slice(int(start / DT), int((start + WINDOW_S) / DT) + 1)
        rows.append((float(start), float(start + WINDOW_S), float(np.sqrt(np.mean(w.weighted[span] ** 2)))))
    return rows


def piece_speed(w, i0, i1):
    """区切りを走り抜ける平均の速度 [km/h]（道のり ÷ かかる時間）。"""
    return round(float((i1 - i0) * STEP / (w.t_point[i1] - w.t_point[i0]) * 3.6), 1)


def index_line(w, u, lane=None):
    """1本の線の波形を区切りに分け、(線, 属性) を順に返す。

    w は制限速度の記録を使った波形、u は全線を一律の上限の速度とした波形、
    lane は車線の数で速度を調整した波形（なければ、その値は付けない）。
    """
    n = len(w.raw)
    windows = window_doses(w)
    per_piece = int(PIECE_M / STEP)
    margin = int((WINDOW_M - PIECE_M) / 2 / STEP)
    for i0 in range(0, n - 1, per_piece):
        i1 = min(i0 + per_piece, n - 1)
        w0, w1 = max(i0 - margin, 0), min(i1 + margin, n - 1)
        in_window = (w.t >= w.t_point[w0]) & (w.t <= w.t_point[w1])
        window_km = (w1 - w0) * STEP / 1000.0
        if in_window.sum() < 2 or window_km <= 0:
            continue
        in_window_u = (u.t >= u.t_point[w0]) & (u.t <= u.t_point[w1])
        lane_attrs = {}
        if lane is not None:
            in_window_l = (lane.t >= lane.t_point[w0]) & (lane.t <= lane.t_point[w1])
            lane_attrs = {
                # 車線の数で速度を調整した場合の、揺れの強さと速度。one_lane は、1車線とみなした長さの割合
                "dose_lane": round(float(np.sqrt(np.mean(lane.weighted[in_window_l] ** 2))), 4),
                "speed_lane": piece_speed(lane, i0, i1),
                "one_lane": round(float(np.mean(lane.one_lane[i0 : i1 + 1])), 2),
            }
        yield shapely.LineString(w.raw[i0 : i1 + 1]), {
            **lane_attrs,
            # 未舗装と記録された長さの割合と、その路線の線に未舗装の部分があるか（未舗装を含める計算のときだけ、値が入る）
            "unpaved": round(float(np.mean(w.unpaved[i0 : i1 + 1])), 2),
            "line_unpaved": bool(w.unpaved.any()),
            "index": round(g.simple_index(w.a_lat[in_window], window_km), 3),
            "dose": round(float(np.sqrt(np.mean(w.weighted[in_window] ** 2))), 4),
            # この区切りにかかる 5 分の窓のうち、いちばん強い値（順位表の区間の peak と同じ物差し）。窓が取れない短い線では、値なし
            "dose5": round(max(d for a, b, d in hit), 4) if (hit := [x for x in windows if x[0] < w.t_point[i1] and x[1] > w.t_point[i0]]) else None,
            "speed": piece_speed(w, i0, i1),
            "a_max": round(float(np.max(np.abs(w.a_lat[in_window]))), 2),
            # 制限速度の記録がある長さの割合と、その区切りの上限の速度（最も多い値）
            "tagged": round(float(np.mean(w.tagged[i0 : i1 + 1])), 2),
            "limit": float(np.bincount(w.limits[i0 : i1 + 1].astype(int)).argmax()),
            # 全線を一律 60 km/h とした場合の、2つの指数と速度
            "dose_u60": round(float(np.sqrt(np.mean(u.weighted[in_window_u] ** 2))), 4),
            "index_u60": round(g.simple_index(u.a_lat[in_window_u], window_km), 3),
            "speed_u60": piece_speed(u, i0, i1),
        }


def main():
    ctx = load_context(lane=LANE_MODE)
    print(f"交差点: {len(ctx.junctions)} 個（半径 {JUNCTION_RADIUS_M:.0f} m をマスク）")
    road_km = ctx.roads.length.to_numpy() / 1000
    for rule, label in (("tagged", "速度タグ"), ("default", "既定値")):
        km = road_km[ctx.rules == rule].sum()
        print(f"速度規則・{label}: {km:.3f} km（元の道路長の {km / road_km.sum():.3%}）")

    rows = []
    point_count = masked_count = 0
    for road in ctx.merged.itertuples():
        w = line_waveform(road.geometry, ctx)
        if w is None:
            continue
        point_count += len(w.raw)
        masked_count += np.count_nonzero(w.masked)
        u = line_waveform(road.geometry, ctx, UNIFORM_KMH)
        lane = line_waveform(road.geometry, ctx, lane=True) if LANE_MODE else None
        for piece, attrs in index_line(w, u, lane):
            rows.append({"ref": road.ref, "road_class": road.road_class, "highway": road.highway, **attrs, "geometry": piece})
    print(f"マスクした再標本点: {masked_count} / {point_count}（{masked_count / point_count:.3%}）")

    pieces = gpd.GeoDataFrame(rows, crs=ctx.merged.crs)
    out = OUT
    pieces.to_file(WORK / f"pieces{VARIANT}.gpkg")
    if UNPAVED:
        # 未舗装を含める計算では、未舗装の部分がある路線の線の区切りだけを、別のファイルで地図に渡す
        # （ほかの線は、ふだんの roads.geojson と同じなので、重ねて描く）
        extra = pieces[pieces["line_unpaved"]]
        extra[[column for column in MAP_COLUMNS[:-1] + ["unpaved", "geometry"] if column in extra.columns]].to_crs(4326).to_file(
            out / "roads_unpaved.geojson", driver="GeoJSON", COORDINATE_PRECISION=6
        )
        print(f"区切り: {len(pieces)} 個。うち、未舗装の部分がある線の区切り: {len(extra)} 個、{extra.length.sum() / 1000:.0f} km（未舗装は {(extra.length * extra['unpaved']).sum() / 1000:.0f} km）")
        return
    # 地図用のデータには、表示に使う値だけを入れる（本格版・制限速度の記録を使う設定の値）。
    # ほかの設定の値（簡易版、一律 60 km/h）は、pieces.gpkg には残してある
    lonlat = pieces[[column for column in MAP_COLUMNS if column in pieces.columns]].to_crs(4326)
    lonlat.to_file(out / "roads.geojsonl", driver="GeoJSONSeq")  # タイル作成用
    lonlat.to_file(out / "roads.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)  # 地図でそのまま読む用

    print(f"区切り: {len(pieces)} 個、{pieces.length.sum() / 1000:.0f} km")
    print(pieces[["index", "index_u60", "dose", "dose_u60", "speed", "a_max"]].describe(percentiles=[0.5, 0.9, 0.99]).round(3).to_string())


if __name__ == "__main__":
    main()
