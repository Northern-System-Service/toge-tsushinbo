"""走りにくさ（道の造りから見た、運転の大変さ）のランクと順位表を作る。

実行: PREF=gunma .venv/bin/python pipeline/09_difficulty.py（05_width.py のあと）
      未舗装と記録された道も含めるには UNPAVED=1 を付ける（run_unpaved.sh で、未舗装を含める計算を作ってある県）。
      pipeline/run_difficulty.sh が、どちらで動かすかを決める。
出力: data/out/<県>/roads_difficulty.pmtiles（500 m の区切りごとのランクと点）
      data/out/<県>/segments_difficulty.geojson、ranking_difficulty.csv（走りにくい区間の順位表）
      data/out/<県>/difficulty.json（ランクごとの長さなど）

ランク（A〜D）は、国土交通省「道路の走りやすさマップ」の、郊外・山地の道の判定の手順にならって、
手元のデータに合わせて条件を変えた、独自の色分け。国の評価の再現ではない。
変えた点: すれ違いが難しい道の基準（国は幅 3.5 m 以下が少しでもあれば。ここでは幅 3 m 未満が 2 割以上、または幅 5.5 m 未満が半分以上でカーブのある所）、車線の数の決め方
（道の幅が 5.5 m 未満なら、記録によらず 1 車線とみなす）、未舗装を D にする、歩道・路肩・坂を省く、市街地にも同じ手順を当てる。
速度の仮定は使わない。道の線の形（カーブの半径）、車線の数、道の幅、路面だけで決まる。

D の中の順位（走りにくさの点）は、独自の決め方で、公的な根拠はない。
道の幅の区分が粗い（3 m 未満、3〜5.5 m、…）ので、狭さの差を細かくは付けられない。
そのため、点の差は、主にカーブのきつさで付く。
2 km に足りない区間は、区間の全体の平均の点で比べる。点の細かい差に、意味はない。

"""

import importlib
import json

import geopandas as gpd
import numpy as np
import shapely

import geometry as g
import waveform as wf
from config import EPSG, OUT, UNPAVED, WORK

seg = importlib.import_module("04_segments")
tiles = importlib.import_module("07_tiles")

PIECE = 50  # 区切りの点の数（500 m）
# 国の基準: 区間の 90% 以上が、その速度で曲がれるカーブかどうかで判定する
SHARE = 0.9
R60, R40, R30 = 150.0, 60.0, 30.0  # 60・40・30 km/h に相当するカーブの半径 [m]（道路構造令の最小曲線半径）
R15 = 15.0  # とくにきついカーブ（ヘアピンなど）の半径 [m]
# 1 車線の区切りのうち、幅 5.5 m 未満（3 m 未満と 3〜5.5 m の区分）がこの割合以上なら「すれ違いが難しい」とする。
# 国の基準は「幅 3.5 m 以下の所が、区間に少しでもあれば」だが、手元の幅の区分には 3.5 m の境目がない。
# 幅 3 m 未満を基準にすると、国の地図で D の 18 区間のうち 3 しか D にならなかった。幅 5.5 m 未満にすると 17。
# 割合を 2〜8 割に変えても、国の地図との一致は同じだった
NARROW_SHARE = 0.5
NARROW_HARD = 0.2  # 幅 3 m 未満がこの割合以上なら、カーブによらず D
UNPAVED_D = 0.5  # 未舗装がこの割合以上なら D にする（独自。国の評価には、路面の項目がない）
RUN_FULL_KM = 5.0  # 1 車線がこの長さ続けば、その項を満点（0.5 点）にする
WINDOW_KM = 2.0  # 順位を決める範囲。区間の中で、いちばん点の高い 2 km（2 km に足りない区間は、区間の全体）
MIN_KM = 1.0  # 区間の最小の長さ
CLOSED_NEAR_M = 50.0  # 区間の端からこの距離以内に、同じ路線の通行止めの線があれば、「通行止めの区間につながる」とする
RANKS = {"A": 1, "B": 2, "C": 3, "D": 4}
LABELS = {"A": "走りやすい", "B": "やや走りやすい", "C": "やや走りにくい", "D": "走りにくい"}


def judge(one_lane, r60, r40, r30, narrow3, narrow55, unpaved):
    """500 m の区切りのランク。引数は、その区切りの中での長さの割合。"""
    if unpaved >= UNPAVED_D:
        return "D"
    if one_lane < 0.5:  # 2 車線以上
        return "A" if r60 >= SHARE else "B" if r40 >= SHARE else "C"
    # 1 車線: 急カーブ（半径 30 m 未満）が 1 割を超えるか、幅 3 m 未満が 2 割以上か、
    # 幅 5.5 m 未満が半分以上で、かつ 40 km/h で曲がれないカーブ（半径 60 m 未満）が 1 割を超えるなら D
    if r30 < SHARE or narrow3 >= NARROW_HARD:
        return "D"
    return "D" if (narrow55 >= NARROW_SHARE and r40 < SHARE) else "C"


def one_lane_by_width(w, width, oneway):
    """点ごとに、1 車線とみなすかどうか。

    道の幅のデータ（国土数値情報）で 5.5 m 未満なら、OpenStreetMap に「2 車線」と記録されていても 1 車線とみなす。
    幅が 5.5 m 以上か、幅がわからない所は、これまでどおり（OpenStreetMap の記録。記録がなければ幅から）。
    国の手順の要は「すれ違えるか」で、幅 5.5 m 未満の道には 2 車線ぶんの幅がないため。
    狭い国道に「2 車線」と記録されていて、走りにくさが低く出ていた。

    ただし、一方通行の線（oneway）は 1 車線とみなさない。上下線が別々に描かれた道（中央分離帯のある道、
    バイパス、日高自動車道など）の片側で、国土数値情報の幅も片側だけの幅のため、5.5 m 未満になりやすい。
    対向車のいない道には「すれ違えるか」が当てはまらない。カーブの計算（waveform.py）でも、一方通行で 1 車線の線は 1 車線としない。
    """
    return np.where(oneway, False, np.where(np.isin(width, (1, 2)), True, w.one_lane))


def line_pieces(w, radius, width, one_lane):
    """1 本の線を 500 m ごとに区切り、ランクと、走りにくさの点の材料を返す。one_lane は、点ごとの 1 車線の判定。"""
    sharp = radius < R30
    starts = np.flatnonzero(sharp & ~np.r_[False, sharp[:-1]])  # 急カーブの始まり（続く所を 1 つと数える）
    n = len(w.raw)
    rows = []
    for i0 in range(0, n - 1, PIECE):
        i1 = min(i0 + PIECE, n - 1)
        s = slice(i0, i1 + 1)
        one = float(np.mean(one_lane[s]))
        narrow3 = float(np.mean(width[s] == 1))
        narrow55 = float(np.mean(np.isin(width[s], (1, 2))))
        r60, r40, r30 = (float(np.mean(radius[s] >= r)) for r in (R60, R40, R30))
        unpaved = float(np.mean(w.unpaved[s]))
        rows.append({
            "i0": i0, "i1": i1, "km": (i1 - i0) * wf.STEP / 1000.0,
            "grade": judge(one, r60, r40, r30, narrow3, narrow55, unpaved),
            "one": one, "narrow3": narrow3, "narrow55": narrow55,
            # 狭さ: 幅 3 m 未満は 1、3〜5.5 m は 0.5
            "narrow": float(np.mean(np.where(width[s] == 1, 1.0, np.where(width[s] == 2, 0.5, 0.0)))),
            # カーブ: 半径 30 m 未満の長さの割合 × 4 ＋ 半径 15 m 未満の割合 × 6（上限なし）
            "curve": 4.0 * (1.0 - r30) + 6.0 * float(np.mean(radius[s] < R15)),
            "unpaved": unpaved,
            "sharp_n": int(((starts >= i0) & (starts <= i1)).sum()),
        })
    # 1 車線の区切りが、どのくらい続いているか（待避所の有無は測っていない）
    k = 0
    while k < len(rows):
        j = k
        if rows[k]["one"] >= 0.5:
            while j + 1 < len(rows) and rows[j + 1]["one"] >= 0.5:
                j += 1
            run = sum(r["km"] for r in rows[k : j + 1])
        else:
            run = 0.0
        for r in rows[k : j + 1]:
            r["run_km"] = run
            # 走りにくさの点 = 1 車線 ＋ 狭さ ＋ カーブ ＋ 未舗装 ＋ 1 車線が続く長さ × 0.5
            r["points"] = r["one"] + r["narrow"] + r["curve"] + r["unpaved"] + 0.5 * min(run / RUN_FULL_KM, 1.0)
        k = j + 1
    return rows


def best_window(points, km):
    """いちばん点の高い WINDOW_KM の、平均の点（点 × 長さ の合計を、範囲の長さで割る）。

    区間が WINDOW_KM に足りなければ、区間の全体の平均の点になる。以前は足りない分を 0 点として WINDOW_KM で割っていて、
    1〜2 km の区間（全体の約 45%）の点が、構造的に低く出ていた。
    """
    window = min(WINDOW_KM, float(np.sum(km)))
    best = 0.0
    for a in range(len(points)):
        total = length = 0.0
        for b in range(a, len(points)):
            take = min(km[b], window - length)
            total += points[b] * take
            length += take
            if length >= window - 1e-9:
                break
        if length >= window - 1e-9:
            best = max(best, total / window)
    return best


def closed_lines(crs):
    """通行不可・関係者のみと記録された線（計算から除いている線）と、その路線番号を返す。"""
    roads = gpd.read_file(WORK / "roads.gpkg").to_crs(crs)
    _, excluded = g.drop_not_drivable(roads, keep_unpaved=UNPAVED)
    excluded = excluded[excluded["not_drivable"] == "no_access"]
    return excluded.geometry.to_numpy(), [set(str(ref).split(";")) if isinstance(ref, str) else set() for ref in excluded["ref"]]


def leads_to_closed(line, ref, tree, refs):
    """区間の端のすぐ先で、同じ路線が通行止めになっているか。

    通り抜けられない道（峠の手前で通行止めになる道など）に、印を付けるために使う。季節だけの通行止めにも
    同じ記録が使われることがあり、ほかの道で抜けられる場合もあるので、順位からは外さない。
    """
    ends = shapely.points([line.coords[0], line.coords[-1]])
    for end in ends:
        for i in tree.query(end, predicate="dwithin", distance=CLOSED_NEAR_M):
            if str(ref) in refs[i]:
                return True
    return False


def main():
    ctx = wf.load_context(lane=True)
    road_names = ctx.roads["name"].to_numpy()
    pieces, segments = [], []
    piece_ways = []  # 区切りごとの、点が乗っている元の線の番号（2 つの路線が重なる道を、割合で二重に数えないために使う）
    way_lines = np.zeros(len(ctx.roads), dtype=int)  # 元の線ごとの、それを通る路線の線の数
    # 記録の多さ（区切りごとの、車線の数・路面・道の幅の記録がある点の割合）。県どうしを比べるときの注意に使う
    lanes_known = ~np.isnan(ctx.osm_lanes)
    oneway_ways = ctx.roads["oneway"].isin(("yes", "-1", "1", "true")).to_numpy()  # 元の線ごとの、一方通行か
    surface_known = ctx.roads["surface"].notna().to_numpy()
    piece_records = []
    for road in ctx.merged.itertuples():
        w = wf.line_waveform(road.geometry, ctx, lane=True)
        if w is None:
            continue
        # 県道になっている自転車道は、車の道ではないので外す
        if np.mean([isinstance(name, str) and "自転車道" in name for name in road_names[w.nearest]]) >= 0.5:
            continue
        kappa = g.signed_curvature(g.smooth(w.raw))
        kappa[w.masked] = 0.0
        radius = np.where(np.abs(kappa) > 1e-9, 1.0 / np.maximum(np.abs(kappa), 1e-9), np.inf)
        hit = ctx.width_tree.query_nearest(shapely.points(w.raw), max_distance=wf.WIDTH_MATCH_M, all_matches=False)
        width = np.zeros(len(w.raw), dtype=int)  # 0: 不明、1: 3 m 未満、2: 3〜5.5 m、3: 5.5〜13 m、4: 13 m 以上
        width[hit[0]] = ctx.width_codes[hit[1]]
        rows = line_pieces(w, radius, width, one_lane_by_width(w, width, oneway_ways[w.nearest]))
        way_lines[np.unique(w.nearest)] += 1
        for r in rows:
            s = slice(r["i0"], r["i1"] + 1)
            piece_ways.append(w.nearest[s])
            piece_records.append((lanes_known[w.nearest[s]].mean(), surface_known[w.nearest[s]].mean(), (width[s] > 0).mean()))
            codes = width[s][width[s] > 0]
            pieces.append({
                "ref": road.ref, "road_class": road.road_class,
                "grade": RANKS[r["grade"]],  # 1: A、2: B、3: C、4: D
                "points": round(r["points"], 2),
                "one_lane": round(r["one"], 2), "narrow3": round(r["narrow3"], 2), "narrow55": round(r["narrow55"], 2),
                "curve": round(r["curve"], 2), "sharp_n": r["sharp_n"], "unpaved": round(r["unpaved"], 2), "run_km": round(r["run_km"], 1),
                "w": int(np.bincount(codes).argmax()) if len(codes) >= 0.5 * (r["i1"] - r["i0"] + 1) else 0,
                "geometry": shapely.LineString(w.raw[s]),
            })
        # D の区切りが続く部分を区間にする（間に D でない区切りが 1 つだけなら、つなげる）
        is_d = np.array([r["grade"] == "D" for r in rows])
        for k in range(1, len(is_d) - 1):
            if not is_d[k] and is_d[k - 1] and is_d[k + 1]:
                is_d[k] = True
        k = 0
        while k < len(rows):
            if not is_d[k]:
                k += 1
                continue
            j = k
            while j + 1 < len(rows) and is_d[j + 1]:
                j += 1
            part = rows[k : j + 1]
            km = np.array([r["km"] for r in part])
            if km.sum() >= MIN_KM:
                i0, i1 = part[0]["i0"], part[-1]["i1"]
                length = (i1 - i0) * wf.STEP / 1000.0
                average = lambda key: float(np.average([r[key] for r in part], weights=km))  # noqa: E731
                segments.append({
                    "ref": road.ref, "road_class": road.road_class,
                    "peak": best_window([r["points"] for r in part], km),
                    "mean": average("points"), "length_km": length,
                    "narrow3_share": average("narrow3"), "narrow55_share": average("narrow55"),
                    "one_lane_share": average("one"), "unpaved_share": average("unpaved"),
                    "sharp_per_km": sum(r["sharp_n"] for r in part) / length, "run_km": max(r["run_km"] for r in part),
                    "permit_share": float(np.mean(ctx.permit[w.nearest[i0 : i1 + 1]])),
                    "road_name": seg.typical(road_names[w.nearest[i0 : i1 + 1]]),
                    "line": road.geometry, "from_m": i0 * wf.STEP, "to_m": i1 * wf.STEP,
                    "geometry": shapely.LineString(w.raw[i0 : i1 + 1]),
                })
            k = j + 1

    pieces = gpd.GeoDataFrame(pieces, crs=ctx.merged.crs)
    # ランクごとの長さの割合。2 つの路線が重なる道は、路線ごとに 1 回ずつ計算されているので、
    # 区切りの長さを「その道を通る路線の数」で割って、同じ道を 1 回だけ数える
    weight = np.array([float(np.mean(1.0 / np.maximum(way_lines[ways], 1))) for ways in piece_ways])
    km = pieces.length.to_numpy() / 1000.0 * weight
    shares = {name: round(float(km[pieces["grade"] == code].sum() / km.sum()), 4) for name, code in RANKS.items()}
    rec = np.array(piece_records)
    records = {name: round(float(np.average(rec[:, i], weights=km)), 3) for i, name in enumerate(("lanes", "surface", "width"))}
    print("記録のある割合: 車線の数 {lanes:.0%}、路面 {surface:.0%}、道の幅 {width:.0%}".format(**records))
    print(f"区切り: {len(pieces)} 個、{pieces.length.sum() / 1000:.0f} km（重なる路線を 1 回だけ数えると {km.sum():.0f} km）。ランクの割合: " + "、".join(f"{name} {share:.1%}" for name, share in shares.items()))
    tiles.write_tiles(pieces.to_crs(4326), OUT / "roads_difficulty.pmtiles")

    columns = ["rank", "name", "road_class", "ref", "routes", "place", "pass_name", "near_pass", "road_name", "peak", "mean", "length_km",
               "narrow3_share", "narrow55_share", "one_lane_share", "unpaved_share", "sharp_per_km", "run_km", "permit_share", "closed_ahead", "rank_dose"]
    if segments:
        ranked = gpd.GeoDataFrame(segments, crs=ctx.merged.crs)
        ranked = seg.name_segments(seg.drop_duplicates(ranked))
        ranked.insert(0, "rank", np.arange(1, len(ranked) + 1))
        closed, closed_refs = closed_lines(ctx.merged.crs)
        closed_tree = shapely.STRtree(closed)
        ranked["closed_ahead"] = [leads_to_closed(row.geometry, row.ref, closed_tree, closed_refs) for row in ranked.itertuples()]
        # 酔い道（カーブの揺れ）の順位表で、同じ道が何位にあたるか
        lateral = gpd.read_file(OUT / "segments.geojson")
        ranked["rank_dose"] = seg.match_ranks(ranked, lateral.to_crs(EPSG)) if len(lateral) else None
        for column, digits in (("peak", 2), ("mean", 2), ("length_km", 1), ("narrow3_share", 2), ("narrow55_share", 2), ("one_lane_share", 2),
                               ("unpaved_share", 2), ("sharp_per_km", 1), ("run_km", 1), ("permit_share", 2)):
            ranked[column] = ranked[column].round(digits)
        ranked[columns].to_csv(OUT / "ranking_difficulty.csv", index=False, encoding="utf-8-sig")
        ranked.drop(columns=["line", "from_m", "to_m"], errors="ignore").to_crs(4326).to_file(OUT / "segments_difficulty.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
        count, closed_count = len(ranked), int(ranked["closed_ahead"].sum())
        print(f"通行止めの区間につながる区間: {closed_count} 個（順位からは外さず、印を付ける）")
        print(f"走りにくさの順位表: {count} 区間、{ranked['length_km'].sum():.0f} km。上位 5: " + "、".join(ranked["name"].head(5)))
    else:
        import pandas as pd

        pd.DataFrame(columns=columns).to_csv(OUT / "ranking_difficulty.csv", index=False, encoding="utf-8-sig")
        (OUT / "segments_difficulty.geojson").write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
        count = closed_count = 0
        print("走りにくさの順位表: 0 区間")

    result = {
        "segments": count,
        "closed_ahead": closed_count,  # 端のすぐ先で、同じ路線が通行止めになっている区間の数
        "shares": shares,  # ランクごとの、道の長さの割合（対象の道＝国道・県道などの中で。重なる路線は 1 回だけ数える）
        "labels": LABELS,
        # 記録のある割合（道の長さで。OpenStreetMap の車線の数と路面、国土数値情報の道の幅）。県によって大きく違う
        "records": records,
        "unpaved_included": UNPAVED,  # 未舗装と記録された道も含めて計算したか
        "basis": (
            "国土交通省「道路の走りやすさマップ」の、郊外・山地の道の判定の手順にならって、条件を変えた独自の色分け。国の評価の再現ではない。"
            "変えた点: 1 車線の道のうち、幅 3 m 未満が 2 割以上か、幅 5.5 m 未満が半分以上でカーブ（半径 60 m 未満）が 1 割を超えるか、急カーブ（半径 30 m 未満）が 1 割を超える区切りを D とした（国は、幅 3.5 m 以下の所や急カーブが続く 1 車線の道）。"
            "道の幅が 5.5 m 未満の道は、車線の数の記録によらず 1 車線とみなした。未舗装が半分以上の区切りは D とした。"
            "歩道、路肩、坂は入れていない。市街地にも同じ手順を当てている。"
        ),
    }
    (OUT / "difficulty.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出しました: {OUT / 'difficulty.json'}")


if __name__ == "__main__":
    main()
