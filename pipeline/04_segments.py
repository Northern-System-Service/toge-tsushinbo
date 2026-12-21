"""酔いやすい区間を取り出し、順位表を作る。

実行: .venv/bin/python pipeline/04_segments.py（03_index.py、01b_places.py のあと）
出力: data/out/<県>/ranking<モード>.csv（順位表）、segments<モード>.geojson（区間の線、緯度経度）
      モードは MODES のとおり4つ（指数 2 種類 × 速度の決め方 2 種類）。

走行時間で WINDOW_S（5 分）ぶんの窓を STRIDE_S ずつずらし、窓ごとに揺れの強さ
（4〜30 秒の周期の横加速度の RMS）を計算する。基準を超えた窓をつなげて区間にする。
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

import geometry as g
from waveform import DT, LANE_MODE, OUT, STEP, VARIANT, WORK, line_waveform, load_context

WINDOW_S = 300.0  # 窓の長さ [s]
STRIDE_S = 60.0  # 窓をずらす幅 [s]
# 順位表のモード。指数（metric）2種類と、速度の決め方（uniform_kmh）2種類の、4つの組み合わせ。
# uniform_kmh が None なら制限速度の記録を使い、数値なら全線をその上限の速度で計算する。
# threshold は区間として拾う基準（下の DOSE_THRESHOLD）
# 揺れの強さ（4〜30 秒の周期の横加速度の RMS）で、区間として拾う基準 [m/s²]。
# 群馬県で、対象の道の長さの約 13% がこの値以上になるように決めた。
# 掲載する量を調整するための区切りで、「酔う・酔わない」の境目ではない。
DOSE_THRESHOLD = 1.4
MODES = {
    "dose": {"suffix": "", "label": "本格版・制限速度の記録を使う", "metric": "dose", "uniform_kmh": None, "threshold": DOSE_THRESHOLD},
    "simple": {"suffix": "_simple", "label": "簡易版・制限速度の記録を使う", "metric": "simple", "uniform_kmh": None, "threshold": 15.0},
    "u60": {"suffix": "_u60", "label": "本格版・一律 60 km/h", "metric": "dose", "uniform_kmh": 60.0, "threshold": DOSE_THRESHOLD},
    "lane": {"suffix": "_lane", "label": "本格版・車線の数で速度を調整", "metric": "dose", "uniform_kmh": None, "lane": True, "threshold": DOSE_THRESHOLD},
    "simple_u60": {"suffix": "_simple_u60", "label": "簡易版・一律 60 km/h", "metric": "simple", "uniform_kmh": 60.0, "threshold": 15.0},
}
# 実際に作る順位表。今は「本格版・制限速度の記録を使う」と、「本格版・車線の数で速度を調整」（LANE_MODE のとき）の 2 つ。
# ほかの設定（簡易版、一律 60 km/h）の計算は残してあるので、ここに足せば、また作れる
ENABLED = ("dose", "lane") if LANE_MODE else ("dose",)
MIN_LENGTH_M = 1000.0  # これより短い区間は捨てる
DUPLICATE_M = 50.0  # この距離以内を並走する区間は、同じ道とみなす
DUPLICATE_SHARE = 0.5  # 区間の長さのこの割合以上が重なれば、重複とする
PASS_M = 300.0  # 峠の地点が区間からこの距離以内なら、峠の名前を付ける
BORDER_M = 50.0  # 区間の端が市町村の範囲からこの距離以内なら、その市町村にあるとみなす
MATCH_M = 30.0  # 別のモードの順位表と比べるときに、同じ道とみなす距離
NEAR_PASS_M = 10000.0  # 同じ路線の上で、峠までの道のりがこの距離以内なら「〜の近く」と添える（つづら折りでは道のりが長くなる）


def window_scores(w, metric):
    """窓ごとの (開始時刻, 終了時刻, 指数) を返す。窓の長さは、どれも WINDOW_S。

    metric が "dose" なら 4〜30 秒の周期の横加速度の RMS、"simple" なら切り返しの回数 × 横加速度の RMS。
    走り抜けるのに WINDOW_S かからない線は、窓を取れないので、順位表に入れない
    （短い時間で測った値を、5 分間の値と同じ物差しで並べないため）。
    """
    total = w.t[-1] if len(w.t) else 0.0
    if total < WINDOW_S:
        return []
    starts = list(np.arange(0.0, total - WINDOW_S + 1e-9, STRIDE_S))
    if total - WINDOW_S - starts[-1] > 1.0:
        starts.append(total - WINDOW_S)  # 線の終わりの近くも測れるよう、終わりに合わせた窓を足す
    rows = []
    for start in starts:
        end = start + WINDOW_S
        span = slice(int(start / DT), int(end / DT) + 1)
        if metric == "dose":
            score = float(np.sqrt(np.mean(w.weighted[span] ** 2)))
        else:
            i0, i1 = np.searchsorted(w.t_point, [start, end])
            score = g.simple_index(w.a_lat[span], (i1 - i0) * STEP / 1000.0)
        rows.append((float(start), float(end), score))
    return rows


def hot_spans(scores, threshold):
    """基準を超えた窓を、隣り合うもの・重なるものでつなげる。(開始, 終了, 最大の強さ) を返す。"""
    spans = []
    for start, end, score in scores:
        if score < threshold:
            continue
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], end, max(spans[-1][2], score))
        else:
            spans.append((start, end, score))
    return spans


def typical(values):
    """最も多い値を返す。値がなければ None。"""
    values = [v for v in values if v is not None and v == v]
    if not values:
        return None
    unique, counts = np.unique(values, return_counts=True)
    value = unique[counts.argmax()].item()
    return value


def extract_segments(ctx, metric, uniform_kmh, threshold, lane=False):
    road_names = ctx.roads["name"].to_numpy()
    rows = []
    for road in ctx.merged.itertuples():
        w = line_waveform(road.geometry, ctx, uniform_kmh, lane)
        if w is None:
            continue
        for start, end, peak in hot_spans(window_scores(w, metric), threshold):
            i0, i1 = np.searchsorted(w.t_point, [start, end])
            i1 = min(i1, len(w.raw) - 1)
            length = (i1 - i0) * STEP
            if length < MIN_LENGTH_M:
                continue
            in_span = (w.t >= start) & (w.t <= end)
            rows.append({
                "ref": road.ref,
                "road_class": road.road_class,
                "peak": peak,
                "mean": float(np.sqrt(np.mean(w.weighted[in_span] ** 2))),
                "simple": g.simple_index(w.a_lat[in_span], length / 1000.0),
                "length_km": length / 1000.0,
                "minutes": (end - start) / 60.0,
                "speed_kmh": length / (end - start) * 3.6,
                "maxspeed_share": float(np.mean(w.tagged[i0 : i1 + 1])),
                "one_lane_share": float(np.mean(w.one_lane[i0 : i1 + 1])),
                # 許可制の道（一般の車は入れない）である長さの割合
                "permit_share": float(np.mean(ctx.permit[w.nearest[i0 : i1 + 1]])),
                # 未舗装と記録された長さの割合（未舗装を含める計算のときだけ、0 より大きくなる）
                "unpaved_share": float(np.mean(w.unpaved[i0 : i1 + 1])),
                "maxspeed_kmh": typical(w.recorded[i0 : i1 + 1][w.tagged[i0 : i1 + 1]]),
                "road_name": typical(road_names[w.nearest[i0 : i1 + 1]]),
                # 名前付けのために、元の路線の線と、その上での位置を覚えておく
                "line": road.geometry,
                "from_m": i0 * STEP,
                "to_m": i1 * STEP,
                "geometry": shapely.LineString(w.raw[i0 : i1 + 1]),
            })
    if not rows:
        return gpd.GeoDataFrame({"length_km": []}, geometry=[], crs=ctx.merged.crs)
    return gpd.GeoDataFrame(rows, crs=ctx.merged.crs)


def route_order(route):
    """路線の並び順。国道を先に、番号の小さいものを先にする。"""
    road_class, ref = route
    number = g.positive_number(ref)
    return (road_class != "国道", number if number is not None else np.inf, ref)


def drop_duplicates(segments):
    """指数の高い順に見て、すでに残した区間のすぐ近くを並走する区間を除く。

    2つの路線が重なる道（国道299号と462号など）は、同じ道が路線ごとに1回ずつ見つかる。
    どちらが残るかは窓の位置で変わるので、名前に使う路線は並び順の早いほうにそろえ、
    重なる路線は routes にすべて書く。
    """
    segments = segments.sort_values("peak", ascending=False, kind="stable").reset_index(drop=True)
    kept, kept_buffers, routes = [], [], []
    for i, row in enumerate(segments.itertuples()):
        line = row.geometry
        near = [k for k, b in enumerate(kept_buffers) if b.intersects(line)]
        covered = shapely.union_all([kept_buffers[k] for k in near]).intersection(line).length if near else 0.0
        if covered >= DUPLICATE_SHARE * line.length:
            # 最もよく重なる相手の側から見ても重複なら、同じ道の別の路線とみなす
            best = max(near, key=lambda k: kept_buffers[k].intersection(line).length)
            kept_line = segments.geometry.iloc[kept[best]]
            if line.buffer(DUPLICATE_M).intersection(kept_line).length >= DUPLICATE_SHARE * kept_line.length:
                routes[best].add((row.road_class, row.ref))
            continue
        kept.append(i)
        kept_buffers.append(line.buffer(DUPLICATE_M))
        routes.append({(row.road_class, row.ref)})
    segments = segments.iloc[kept].reset_index(drop=True)
    ordered = [sorted(group, key=route_order) for group in routes]
    segments["road_class"] = [group[0][0] for group in ordered]
    segments["ref"] = [group[0][1] for group in ordered]
    segments["routes"] = ["・".join(g.route_label(road_class, ref) for road_class, ref in group) for group in ordered]
    return segments


def name_segments(segments):
    """区間に名前を付ける。

    1. 区間のすぐ近くに峠の地点があれば、峠の名前（路線）
    2. なければ、路線と道の名前（両端の市町村）。同じ路線の先に峠があれば「〜の近く」と添える
    """
    work = WORK
    passes = gpd.read_file(work / "passes.gpkg").to_crs(segments.crs)
    munis = gpd.read_file(work / "municipalities.gpkg").to_crs(segments.crs)
    # 市町村の一覧には、県境の外側 5 km にかかる隣の県の市町村も入っている。
    # 区間は県内だけなので、この県の市町村だけを使う（県境の上にある端が、隣の県の市町村にならないように）。
    area = gpd.read_file(work / "boundary.gpkg").to_crs(segments.crs).union_all()
    munis = munis[munis.representative_point().within(area)].reset_index(drop=True)
    muni_tree = shapely.STRtree(munis.geometry.to_numpy())

    def municipality(point):
        hits = muni_tree.query(point, predicate="intersects")
        if len(hits):
            return munis["name"].iloc[hits[0]]
        # 県境で切った端は、境界線のちょうど上にある。すぐ近くの市町村を使う
        nearest = muni_tree.nearest(point)
        return munis["name"].iloc[nearest] if munis.geometry.iloc[nearest].distance(point) <= BORDER_M else "県外"

    passes["name"] = passes["name"].map(g.clean_name)
    names, pass_names, near_passes, places, road_names = [], [], [], [], []
    for row in segments.itertuples():
        line = row.geometry
        ends = [municipality(shapely.Point(xy)) for xy in (line.coords[0], line.coords[-1])]
        place = ends[0] if ends[0] == ends[1] else f"{ends[0]}〜{ends[1]}"
        route = g.route_label(row.road_class, row.ref)
        road_name = g.clean_name(row.road_name)
        road_names.append(road_name)
        # 道の名前が路線番号の言い換え（「国道18号」など）なら、重ねて書かない
        if isinstance(road_name, str) and road_name and road_name != route and not any(word in road_name for word in ("国道", "県道", "道道", "都道", "府道", "号")):
            route = f"{route} {road_name}"
        pass_name = "・".join(dict.fromkeys(passes[passes.distance(line) <= PASS_M]["name"]))

        # 同じ路線の線の上にある峠のうち、区間からの道のりが近いもの
        near_pass = ""
        if not pass_name:
            on_route = passes[passes.distance(row.line) <= PASS_M]
            best = NEAR_PASS_M
            for pass_point, name in zip(on_route.geometry, on_route["name"]):
                position = row.line.project(pass_point)
                along = max(row.from_m - position, position - row.to_m, 0.0)
                if along <= best:
                    best, near_pass = along, name

        if pass_name:
            names.append(f"{pass_name}（{route}）")
        elif near_pass:
            names.append(f"{route}（{place}、{near_pass}の近く）")
        else:
            names.append(f"{route}（{place}）")
        pass_names.append(pass_name)
        near_passes.append(near_pass)
        places.append(place)
    segments = segments.assign(name=names, pass_name=pass_names, near_pass=near_passes, place=places, road_name=road_names)
    return segments.drop(columns=["line", "from_m", "to_m"])


def maxspeed_note(share, kmh):
    """制限速度の記録の有無を、読める形にする。"""
    if share <= 0 or kmh is None:
        return "なし（60 km/h と仮定）"
    if share >= 0.9:
        return f"あり（{kmh:.0f} km/h）"
    percent = "1% 未満" if share < 0.01 else f"{share:.0%}"
    return f"一部（{percent}、{kmh:.0f} km/h。残りは 60 km/h と仮定）"


def build_ranking(ctx, mode):
    """1つのモードについて、区間を取り出し、重複を除き、名前と順位を付ける。"""
    segments = extract_segments(ctx, mode["metric"], mode["uniform_kmh"], mode["threshold"], mode.get("lane", False))
    if segments.empty:
        print(f"  基準 {mode['threshold']} を超える区間は、ありません")
        return None
    found = f"{len(segments)} 個、{segments['length_km'].sum():.0f} km"
    segments = drop_duplicates(segments)
    print(f"  基準 {mode['threshold']} を超え、{MIN_LENGTH_M / 1000:.0f} km 以上の区間: {found} → 重複を除いて {len(segments)} 個、{segments['length_km'].sum():.0f} km")

    segments = name_segments(segments)
    segments.insert(0, "rank", np.arange(1, len(segments) + 1))
    segments["maxspeed_note"] = [maxspeed_note(s, k) for s, k in zip(segments["maxspeed_share"], segments["maxspeed_kmh"])]
    for column, digits in (("peak", 3), ("mean", 3), ("simple", 1), ("length_km", 1), ("minutes", 0), ("speed_kmh", 0), ("maxspeed_share", 2), ("one_lane_share", 2), ("permit_share", 2), ("unpaved_share", 2)):
        segments[column] = segments[column].round(digits)
    center = segments.geometry.interpolate(0.5, normalized=True).to_crs(4326)
    segments["lat"], segments["lon"] = center.y.round(5), center.x.round(5)
    return segments


def match_ranks(segments, others):
    """区間ごとに、別のモードの順位表で最も長く重なる区間の順位を返す。なければ欠損。"""
    tree = shapely.STRtree(others.geometry.to_numpy())
    ranks = []
    for line in segments.geometry:
        area = line.buffer(MATCH_M)
        best, best_length = None, 0.25 * line.length  # 区間の 1/4 以上が重なるものだけを対応させる
        for i in tree.query(area, predicate="intersects"):
            length = others.geometry.iloc[i].intersection(area).length
            if length > best_length:
                best, best_length = i, length
        ranks.append(None if best is None else int(others["rank"].iloc[best]))
    return pd.array(ranks, dtype="Int64")


def main():
    ctx = load_context(lane=any(MODES[key].get("lane") for key in ENABLED))
    rankings = {}
    for key in ENABLED:
        mode = MODES[key]
        print(f"順位表: {mode['label']}")
        rankings[key] = build_ranking(ctx, mode)

    # それぞれの区間が、ほかのモードでは何位にあたるかを添える
    for key, segments in rankings.items():
        for other, others in rankings.items():
            if other != key and segments is not None:
                segments[f"rank_{other}"] = pd.array([None] * len(segments), dtype="Int64") if others is None else match_ranks(segments, others)

    columns = ["rank", "name", "road_class", "ref", "routes", "place", "pass_name", "near_pass", "road_name", "peak", "mean", "simple", "length_km", "minutes", "speed_kmh", "maxspeed_note", "maxspeed_share", "maxspeed_kmh", "one_lane_share", "permit_share", "unpaved_share", "lat", "lon"]
    for key, segments in rankings.items():
        mode = MODES[key]
        others = [f"rank_{other}" for other in rankings if other != key]
        if segments is None:  # 基準を超える区間がない県。空の順位表を書く
            pd.DataFrame(columns=columns + others).to_csv(OUT / f"ranking{mode['suffix']}{VARIANT}.csv", index=False, encoding="utf-8-sig")
            (OUT / f"segments{mode['suffix']}{VARIANT}.geojson").write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
            print(f"{mode['label']}: 0 区間")
            continue
        segments[columns + others].to_csv(OUT / f"ranking{mode['suffix']}{VARIANT}.csv", index=False, encoding="utf-8-sig")
        segments.to_crs(4326).to_file(OUT / f"segments{mode['suffix']}{VARIANT}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
        print(f"{mode['label']}: {len(segments)} 区間。上位 5: " + "、".join(segments["name"].head(5)))


if __name__ == "__main__":
    main()
