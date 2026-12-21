"""人工のデータで、実際に使っている計算の流れ（波形、区切り、窓、区間、線のまとめ方）を確かめる。

実行: .venv/bin/python pipeline/test_pipeline.py
test_geometry.py は部品の関数を、こちらは 02〜04 と waveform.py を通した計算を確かめる。
"""

import importlib
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import shapely

import geometry as g
import waveform as wf
from test_geometry import winding_road

merge = importlib.import_module("02_merge")
index = importlib.import_module("03_index")
segments = importlib.import_module("04_segments")


def context(lines, maxspeeds):
    """人工の道路から、line_waveform に渡す索引を作る。"""
    limits, rules = zip(*(g.speed_limit(m) for m in maxspeeds))
    junctions = g.junction_points(lines)
    return SimpleNamespace(
        junction_tree=shapely.STRtree(junctions),
        road_tree=shapely.STRtree(lines),
        limits=np.asarray(limits),
        rules=np.asarray(rules),
    )


def test_waveform():
    road = winding_road()
    w = wf.line_waveform(road, context([road], [None]))
    assert not w.unpaved.any()  # 未舗装の印がない索引では、すべて舗装として扱う
    # 未舗装と記録された道は、上限の速度を下げて索引に入れる（load_context と同じ決め方）。その速度を超えない
    ctx = context([road], [None])
    ctx.unpaved = np.array([True])
    ctx.limits = np.minimum(ctx.limits, wf.UNPAVED_KMH)
    slow = wf.line_waveform(road, ctx)
    assert slow.unpaved.all() and slow.v.max() <= wf.UNPAVED_KMH / 3.6 + 1e-9
    assert np.sqrt(np.mean(slow.weighted**2)) < np.sqrt(np.mean(w.weighted**2))
    # 本格版の波形は、geometry.dose_index と同じ値になる
    assert abs(np.sqrt(np.mean(w.weighted**2)) - g.dose_index(w.a_lat, band=wf.BAND_HZ)[1]) < 1e-9
    # 時刻と点の対応: 最後の点の通過時刻と、波形の終わりがそろう
    assert abs(w.t_point[-1] - w.t[-1]) <= wf.DT, (w.t_point[-1], w.t[-1])
    assert len(w.t) == len(w.a_lat) == len(w.weighted)
    assert len(w.raw) == len(w.v) == len(w.t_point) == len(w.limits)
    assert not w.tagged.any() and np.all(w.limits == 60.0)
    assert w.v.max() <= 60.0 / 3.6 + 1e-9
    assert np.abs(w.a_lat).max() <= wf.A_LAT_MAX + 1e-6

    tagged = wf.line_waveform(road, context([road], ["40"]))
    assert tagged.tagged.all() and tagged.v.max() <= 40.0 / 3.6 + 1e-9
    # 一律の速度では、計算に使う上限だけが変わり、記録の値は変わらない
    uniform = wf.line_waveform(road, context([road], ["40"]), 60.0)
    assert np.all(uniform.limits == 60.0) and np.all(uniform.recorded == 40.0) and uniform.tagged.all()
    assert uniform.t[-1] < tagged.t[-1]

    # T字路から 30 m 以内は、曲率を 0 として扱う
    bent = shapely.LineString([(-500, 0), (0, 0), (0, 500)])
    side = shapely.LineString([(0, 0), (500, 0)])
    crossing = wf.line_waveform(bent, context([bent, side], [None, None]))
    assert crossing.masked.any() and np.abs(crossing.a_lat).max() < 1e-6
    alone = wf.line_waveform(bent, context([bent], [None]))
    assert np.abs(alone.a_lat).max() > 1.0
    print("波形: 本格版の値、時刻の対応、速度の上限、一律の速度、交差点の扱いを確認")


def test_lane():
    # 1車線の道は、上限の速度を下げる。車線の記録を優先し、記録がなければ、道の幅 5.5 m 未満を1車線とみなす
    road = winding_road()
    for lanes, width_code, expected in ((1.0, 3, 50.0), (2.0, 2, 60.0), (np.nan, 2, 50.0), (np.nan, 1, 40.0), (np.nan, 3, 60.0), (np.nan, 0, 60.0)):
        ctx = context([road], [None])
        ctx.width_tree = shapely.STRtree([road] if width_code else [shapely.LineString([(0, 9000), (10, 9000)])])
        ctx.width_codes = np.array([width_code or 1])
        ctx.osm_lanes = np.array([lanes])
        w = wf.line_waveform(road, ctx, lane=True)
        assert w.v.max() <= expected / 3.6 + 1e-9 and w.v.max() > (expected - 1) / 3.6, (lanes, width_code, w.v.max() * 3.6)
        assert bool(w.one_lane.all()) == (expected < 60.0)
    # 制限速度の記録がある道は、低いほうを使う
    ctx = context([road], ["40"]); ctx.width_tree = shapely.STRtree([road]); ctx.width_codes = np.array([2]); ctx.osm_lanes = np.array([np.nan])
    assert wf.line_waveform(road, ctx, lane=True).v.max() <= 40.0 / 3.6 + 1e-9
    print("車線の数: 記録の優先、道の幅からのみなし、速度の上限を確認")


def test_pieces():
    straight = shapely.LineString([(0, 0), (5000, 0)])
    ctx = context([straight], [None])
    w = wf.line_waveform(straight, ctx)
    pieces = list(index.index_line(w, w))
    assert len(pieces) == 10
    # 点は 10 m おきに打つので、線の終わりの 10 m 未満の端数は区切りに入らない
    assert abs(sum(line.length for line, _ in pieces) - (len(w.raw) - 1) * wf.STEP) < 1e-6
    assert 5000.0 - wf.STEP <= sum(line.length for line, _ in pieces) <= 5000.0
    assert all(a["speed"] == 60.0 and a["dose"] == 0.0 and a["index"] == 0.0 for _, a in pieces)

    road = winding_road()
    ctx = context([road], ["40"])
    w, u = wf.line_waveform(road, ctx), wf.line_waveform(road, ctx, 60.0)
    for (line, a), i0 in zip(index.index_line(w, u), range(0, len(w.raw), 50)):
        i1 = min(i0 + 50, len(w.raw) - 1)
        # 区切りの速度は、道のり ÷ かかる時間
        expected = (i1 - i0) * wf.STEP / (w.t_point[i1] - w.t_point[i0]) * 3.6
        assert abs(a["speed"] - expected) < 0.06 and a["speed"] <= 40.0
        assert a["speed_u60"] >= a["speed"] and a["tagged"] == 1.0 and a["limit"] == 40.0
        assert a["dose"] > 0 and a["dose_u60"] > 0
    print("区切り: 数と長さ、速度（道のり ÷ 時間）、記録の割合を確認")


def test_windows():
    straight = shapely.LineString([(0, 0), (20000, 0)])
    w = wf.line_waveform(straight, context([straight], [None]))
    scores = segments.window_scores(w, "dose")
    assert [s[0] for s in scores[:3]] == [0.0, 60.0, 120.0]
    # 線の終わりまで測る。窓の長さは、どれも 5 分
    assert abs(scores[-1][1] - w.t[-1]) < 1e-6 and all(s[2] == 0.0 for s in scores)
    assert all(abs(end - start - segments.WINDOW_S) < 1e-9 for start, end, _ in scores)
    assert all(b[0] > a[0] for a, b in zip(scores, scores[1:]))

    # 走り抜けるのに 5 分かからない線は、窓を取れないので、順位表に入れない
    short = winding_road(length=1500.0)
    w = wf.line_waveform(short, context([short], [None]))
    assert 0.0 < w.t[-1] < segments.WINDOW_S
    for metric in ("dose", "simple"):
        assert segments.window_scores(w, metric) == []

    spans = segments.hot_spans([(0, 300, 0.9), (60, 360, 0.5), (120, 420, 1.2), (480, 780, 0.85), (900, 1200, 0.1)], 0.8)
    assert spans == [(0, 420, 1.2), (480, 780, 0.85)], spans
    print("窓: ずらし方、線の端、短い線、基準を超えた窓のつなぎ方を確認")


def test_duplicates():
    line = shapely.LineString([(0, 0), (3000, 0)])
    other = shapely.LineString([(0, 5000), (3000, 5000)])
    rows = [
        {"ref": "462", "road_class": "国道", "peak": 1.4, "geometry": line},
        {"ref": "299", "road_class": "国道", "peak": 1.3, "geometry": shapely.LineString([(0, 10), (3000, 10)])},
        {"ref": "45", "road_class": "県道", "peak": 1.0, "geometry": other},
        # 長い区間の一部だけに重なる短い区間は、除くが、路線の名前には使わない
        {"ref": "9", "road_class": "国道", "peak": 0.9, "geometry": shapely.LineString([(0, 5010), (1000, 5010)])},
    ]
    kept = segments.drop_duplicates(gpd.GeoDataFrame(rows, crs=6677))
    assert list(kept["ref"]) == ["299", "45"], list(kept["ref"])
    assert list(kept["routes"]) == ["国道299号・国道462号", "県道45号"], list(kept["routes"])
    assert list(kept["peak"]) == [1.4, 1.0]

    assert segments.maxspeed_note(0.0, None).startswith("なし")
    assert segments.maxspeed_note(0.08, 40.0).startswith("一部（8%、40 km/h")
    assert segments.maxspeed_note(0.004, 30.0).startswith("一部（1% 未満")
    assert segments.maxspeed_note(0.95, 50.0) == "あり（50 km/h）"
    print("区間: 重複の除き方、重なる路線の名前、記録の有無の書き方を確認")


def test_merge():
    square = shapely.box(0, 0, 1000, 1000)
    shapely.prepare(square)
    inside = shapely.LineString([(100, 100), (900, 100)])
    assert merge.clip_line(inside, square) == [inside]
    # 出て、戻る線は、中の2本になる。県境の上の点で切る
    crossing = shapely.LineString([(500, 500), (1500, 500), (1500, 800), (500, 800)])
    parts = merge.clip_line(crossing, square)
    assert [round(p.length) for p in parts] == [500, 500], parts
    assert parts[0].coords[-1] == (1000.0, 500.0) and parts[1].coords[0] == (1000.0, 800.0)
    assert merge.clip_line(shapely.LineString([(2000, 0), (3000, 0)]), square) == []
    # 自分自身と交わる線（ループ橋）は、交点で切らない
    loop = shapely.LineString([(100, 500), (600, 500), (600, 800), (400, 800), (400, 200)])
    assert not loop.is_simple and merge.clip_line(loop, square) == [loop]
    through = shapely.LineString([(-200, 500), (600, 500), (600, 800), (400, 800), (400, 200)])
    (part,) = merge.clip_line(through, square)
    assert abs(part.length - (through.length - 200)) < 1e-6

    # 同じ番号の国道と県道: ひと続きの道だけを長いほうの種別にそろえ、離れた道は変えない
    roads = gpd.GeoDataFrame(
        {
            "ref": ["7", "7", "7", "8;9", "D1", None],
            "name": [None, None, None, None, "あおぞらスカイライン", "あおぞらスカイライン"],
            "highway": ["trunk", "primary", "primary", "secondary", "tertiary", "tertiary"],
            "geometry": [
                shapely.LineString([(0, 0), (3000, 0)]),
                shapely.LineString([(3000, 0), (4000, 0)]),
                shapely.LineString([(0, 9000), (2000, 9000)]),
                shapely.LineString([(0, 500), (800, 500)]),
                # 国道でも県道でもない有料道路は、番号ではなく名前でまとめる
                shapely.LineString([(0, 3000), (600, 3000)]),
                shapely.LineString([(600, 3000), (1500, 3000)]),
            ],
        },
        crs=6677,
    )
    merged = merge.merge_by_ref(roads)
    got = sorted((r.ref, r.road_class, round(r.length_m)) for r in merged.itertuples())
    assert got == [("7", "国道", 4000), ("7", "県道", 2000), ("8", "県道", 800), ("9", "県道", 800), ("あおぞらスカイライン", "有料道路", 1500)], got
    assert g.route_label("有料道路", "あおぞらスカイライン") == "あおぞらスカイライン" and g.route_label("県道", "56") == "県道56号"
    print("線のまとめ方: 県境での切り取り、ループ橋、種別の混ざる路線、番号の分け方を確認")


def main():
    test_waveform()
    test_lane()
    test_pieces()
    test_windows()
    test_duplicates()
    test_merge()
    print("すべて通りました")


if __name__ == "__main__":
    main()
