"""計算が済んだ都道府県の一覧と、全国の順位表を作る。

実行: .venv/bin/python pipeline/06_catalog.py（都道府県ごとの計算のあと。順位表を作り直したら、これも実行し直す）
出力: data/out/prefectures.json（画面の都道府県の選択肢、地図の範囲、区間の数）
      data/out/national.geojson、national_lane.geojson（全国の上位 NATIONAL_TOP 区間）
      data/out/national_roads.geojson（その区間に沿う 500 m の区切りの線。全国の表示での色分けに使う）
      走りにくさの計算（09_difficulty.py）があれば、national_difficulty.geojson、national_roads_difficulty.pmtiles も作る
      未舗装を含める計算（run_unpaved.sh）があれば、national_unpaved.geojson などの、名前に _unpaved の付いた組も作る

全国の順位は、都道府県ごとの順位表の区間を、揺れの強さの順に並べ直したもの。計算の方法と基準は、どの都道府県も同じ。
"""

import importlib
import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from config import PREFECTURES, ROOT

OUT = ROOT / "data/out"
NATIONAL_TOP = 100  # 全国の順位表に載せる区間の数
SUFFIXES = {"": "rank_lane", "_lane": "rank_dose"}  # 順位表の接尾辞と、もう一方の設定での順位の列
MARGIN = 0.02  # 地図の範囲の余白（道の広がりに対する割合）
ALONG_M = 20.0  # 区切りの線が、区間からこの距離以内にあれば、その区間に沿っているとみなす
ALONG_SHARE = 0.5  # 区切りの長さのこの割合以上が区間に沿っていれば、全国用の線に入れる
# 区切りが、どの順位表の上位の区間に沿っているかの印
TOP_FLAGS = {"": "top", "_lane": "top_lane", "_msdv": "top_msdv", "_lane_msdv": "top_lane_msdv", "_msdv_ud": "top_msdv_ud", "_lane_msdv_ud": "top_lane_msdv_ud", "_ud": "top_ud", "_lane_ud": "top_lane_ud", "_peak_ud": "top_peak_ud", "_lane_peak_ud": "top_lane_peak_ud"}
# 「アップダウンも数える」（試作）の全国の順位表。酔いの量 ×（1 ＋ 勾配の揺らぎ ÷ UPDOWN_FULL）。勾配の揺らぎは 12_updown.py の updown.json
MSDV_UD = {"": "_msdv_ud", "_lane": "_lane_msdv_ud"}
# 「長く続く揺れも数える」を外したときの、アップダウンも数える順位表。いちばん揺れる 5 分 ×（1 ＋ 勾配の揺らぎ ÷ UPDOWN_FULL）
PEAK_UD = {"": "_peak_ud", "_lane": "_lane_peak_ud"}
# 「アップダウンの順」の全国の順位表。勾配の揺らぎ（g）の大きい順。値のない区間は入れない
UD = {"": "_ud", "_lane": "_lane_ud"}
UPDOWN_FULL = 5.0
UPDOWN_MAX_SHARE10 = 0.1  # 10 m の標高の点がこの割合以上の区間は、勾配の揺らぎを使わない
# 「酔いの量」（長く続く揺れも数える）の順位表。区間の揺れの強さ（mean。区間全体の RMS）× √揺れていた時間（秒）。
# ISO 2631-1 の Motion Sickness Dose Value の考え方を、左右の揺れに当てはめたもの。地図のページの設定「長く続く揺れも数える」で使う
MSDV = {"": "_msdv", "_lane": "_lane_msdv"}  # 順位表の接尾辞 → 酔いの量の順位表を national に入れるときの鍵


def updown_lookup(variant=""):
    """都道府県ごとの updown.json（12_updown.py）。なければ空"""
    out = {}
    for key in PREFECTURES:
        path = OUT / key / "updown.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            for items in data.values():  # 10 m の標高の所が多い区間は、値なしと同じ扱い（13_updown_all.py の MAX_SHARE10 と同じ）
                for item in items.values():
                    if item.get("dem") != "10m" and item.get("share10", 0) >= UPDOWN_MAX_SHARE10:
                        item.pop("g", None)
            out[key] = data
    return out


def msdv(frame):
    return (frame["mean"] * np.sqrt(frame["minutes"] * 60.0)).round(1)


def national_roads(national, variant=""):
    """全国の上位の区間に沿う、500 m の区切りの線を集める。

    全国の表示では、すべての都道府県の線（合計 1 GB 以上）は読み込めないので、上位の区間の部分だけを切り出す。
    道の幅の区分（w）も、属性として入れる。
    """
    prefs = sorted({key for frame in national.values() for key in frame["pref"]}, key=list(PREFECTURES).index)
    parts = []
    for key in prefs:
        epsg = PREFECTURES[key]["epsg"]
        pieces = read_pieces(key, "")
        if variant and (OUT / key / f"roads{variant}.geojson").exists():
            # 未舗装を含める計算では、未舗装の部分がある路線の線を、別のファイルから足す（地図でも重ねて描く）
            pieces = pd.concat([pieces, read_pieces(key, variant)], ignore_index=True)
        pieces["pref"] = key
        lines = pieces.geometry.to_crs(epsg).to_numpy()
        tree = shapely.STRtree(lines)
        for suffix, flag in TOP_FLAGS.items():
            pieces[flag] = 0
            frame = national.get(suffix)
            if frame is None:
                continue
            for segment in frame[frame["pref"] == key].geometry.to_crs(epsg):
                area = segment.buffer(ALONG_M)
                near = tree.query(area, predicate="intersects")
                inside = shapely.length(shapely.intersection(lines[near], area)) >= ALONG_SHARE * shapely.length(lines[near])
                pieces.loc[pieces.index[near[inside]], flag] = 1
        parts.append(pieces[(pieces[list(TOP_FLAGS.values())] > 0).any(axis=1)])
    roads = pd.concat(parts, ignore_index=True)
    roads.to_file(OUT / f"national_roads{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
    print(f"全国の表示に使う区切りの線{variant}: {len(roads)} 個（{len(prefs)} 都道府県）")


def read_pieces(key, variant):
    """都道府県の区切りの線を、道の幅の区分（w）を付けて読む。"""
    pieces = gpd.read_file(OUT / key / f"roads{variant}.geojson")
    width_path = OUT / key / f"width{variant}.json"
    codes = json.loads(width_path.read_text(encoding="utf-8"))["pieces"] if width_path.exists() else None
    pieces["w"] = codes if codes is not None and len(codes) == len(pieces) else 0
    return pieces


def road_bounds(key):
    """対象の道が収まる範囲 [西, 南, 東, 北]。遠い離島で広がりすぎないよう、道の点の 1〜99% の範囲にする。"""
    xy = gpd.read_file(ROOT / "data/work" / key / "merged.gpkg").to_crs(4326).get_coordinates().to_numpy()
    west, south = np.percentile(xy, 1, axis=0)
    east, north = np.percentile(xy, 99, axis=0)
    dx, dy = (east - west) * MARGIN, (north - south) * MARGIN
    return [round(float(v), 3) for v in (west - dx, south - dy, east + dx, north + dy)]


def national_ranking(variant=""):
    """全国の順位表を作って書き出す。variant が "_unpaved" なら、未舗装を含める計算の結果を使う
    （その計算がない都道府県は、ふだんの結果を使う）。都道府県ごとの区間の数と、道の幅の出典も返す。"""
    counts, tables, width_meta = {}, {suffix: [] for suffix in SUFFIXES}, None
    for key, pref in PREFECTURES.items():
        if not (OUT / key / "segments.geojson").exists():
            continue
        use = variant if (OUT / key / f"segments{variant}.geojson").exists() else ""
        counts[key] = {"variant": bool(variant) and use == variant}
        for suffix in SUFFIXES:
            path = OUT / key / f"segments{suffix}{use}.geojson"
            if not path.exists():
                continue
            segments = gpd.read_file(path)
            counts[key][suffix] = len(segments)
            if segments.empty:  # 基準を超える区間がない県
                continue
            segments["pref"], segments["pref_name"], segments["pref_rank"] = key, pref["name"], segments["rank"]
            # アップダウンの値（updown.json）を引く見出し。未舗装を含める計算がない県は、ふだんの順位表を使うので、その見出しで引く
            segments["ud_key"] = suffix + use
            width_path = OUT / key / f"width{use}.json"
            if width_path.exists():
                width = json.loads(width_path.read_text(encoding="utf-8"))
                width_meta = width_meta or {k: v for k, v in width.items() if k not in ("pieces", "segments")}
                by_rank = width["segments"].get(suffix, {})
                segments["width_km"] = [json.dumps(by_rank.get(str(rank))) for rank in segments["rank"]]
            tables[suffix].append(segments)

    national = {}
    for suffix, frames in tables.items():
        if not frames:
            continue
        both = pd.concat(frames, ignore_index=True)
        both["msdv"] = msdv(both)
        frame = both.sort_values("peak", ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
        frame["rank"] = np.arange(1, len(frame) + 1)
        national[suffix] = frame
        # 酔いの量の順の、全国の上位 NATIONAL_TOP 区間（揺れの強さの上位 100 に入らない、長い峠も入る）
        long = both.sort_values("msdv", ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
        long["rank"] = np.arange(1, len(long) + 1)
        national[MSDV[suffix]] = long
        # アップダウンも数えるときの、全国の上位（勾配の揺らぎがない区間は、そのままの酔いの量）
        ud = updown_lookup(variant)
        if ud:
            factor = [1 + ud[pref].get(ud_key, {}).get(str(int(rank)), {}).get("g", 0) / UPDOWN_FULL if pref in ud else 1.0
                      for pref, rank, ud_key in zip(both["pref"], both["pref_rank"], both["ud_key"])]
            both["ud_factor"] = np.round(factor, 3)
            both["msdv_ud"] = (both["msdv"] * both["ud_factor"]).round(1)
            top = both.sort_values("msdv_ud", ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
            top["rank"] = np.arange(1, len(top) + 1)
            national[MSDV_UD[suffix]] = top
            both["peak_ud"] = both["peak"] * both["ud_factor"]
            strong = both.sort_values("peak_ud", ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
            strong["rank"] = np.arange(1, len(strong) + 1)
            national[PEAK_UD[suffix]] = strong
            both["ud_g"] = [ud[pref].get(ud_key, {}).get(str(int(rank)), {}).get("g") if pref in ud else None
                            for pref, rank, ud_key in zip(both["pref"], both["pref_rank"], both["ud_key"])]
            order = both[both["ud_g"].notna()].sort_values(["ud_g", "msdv"], ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
            order["rank"] = np.arange(1, len(order) + 1)
            national[UD[suffix]] = order
    # もう一方の設定での、全国の順位（全国の上位に入っていなければ空）
    for suffix, other_column in SUFFIXES.items():
        if suffix not in national:
            continue
        other = national.get(next(s for s in SUFFIXES if s != suffix))
        lookup = {} if other is None else {(row.pref, row.pref_rank): row.rank for row in other.itertuples()}
        frame = national[suffix]
        pref_ranks = frame[other_column] if other_column in frame.columns else [None] * len(frame)
        frame[other_column] = pd.array([lookup.get((pref, int(rank))) if pd.notna(rank) else None for pref, rank in zip(frame["pref"], pref_ranks)], dtype="Int64")
        frame.drop(columns=["line", "from_m", "to_m"], errors="ignore").to_file(OUT / f"national{suffix}{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
        print(f"全国の順位表{suffix}{variant}: {len(frame)} 区間。上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.peak:.2f}）" for r in frame.head(5).itertuples()))
        print("  都道府県ごとの数: " + "、".join(f"{name} {count}" for name, count in frame["pref_name"].value_counts().items()))
    # アップダウンも数えるときの順位表を書き出す（もう一方の設定での順位は付けない）
    for suffix, key in MSDV_UD.items():
        if key in national:
            national[key].drop(columns=["line", "from_m", "to_m"], errors="ignore").to_file(OUT / f"national_msdv_ud{suffix}{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
            print(f"全国のアップダウンも数えた順位表{suffix}{variant}: 上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.msdv_ud:.0f}）" for r in national[key].head(5).itertuples()))
    for suffix, key in PEAK_UD.items():
        if key in national:
            national[key].drop(columns=["line", "from_m", "to_m"], errors="ignore").to_file(OUT / f"national_peak_ud{suffix}{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
            print(f"全国のいちばん揺れる 5 分 × アップダウンの順位表{suffix}{variant}: 上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.peak_ud:.2f}）" for r in national[key].head(5).itertuples()))
    for suffix, key in UD.items():
        if key in national:
            national[key].drop(columns=["line", "from_m", "to_m"], errors="ignore").to_file(OUT / f"national_ud{suffix}{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
            print(f"全国のアップダウンの順位表{suffix}{variant}: 上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.ud_g:.1f}%）" for r in national[key].head(5).itertuples()))
    # 酔いの量の順位表を書き出す。もう一方の設定（車線の数で調整）での順位は、もう一方の酔いの量の順位表での順位
    for suffix, key in MSDV.items():
        if key not in national:
            continue
        frame = national[key]
        other = national.get(MSDV[next(s for s in SUFFIXES if s != suffix)])
        lookup = {} if other is None else {(row.pref, row.pref_rank): row.rank for row in other.itertuples()}
        other_column = SUFFIXES[suffix]
        pref_ranks = frame[other_column] if other_column in frame.columns else [None] * len(frame)
        frame[other_column] = pd.array([lookup.get((pref, int(rank))) if pd.notna(rank) else None for pref, rank in zip(frame["pref"], pref_ranks)], dtype="Int64")
        frame.drop(columns=["line", "from_m", "to_m"], errors="ignore").to_file(OUT / f"national_msdv{suffix}{variant}.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
        print(f"全国の酔いの量の順位表{suffix}{variant}: {len(frame)} 区間。上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.msdv:.0f}）" for r in frame.head(5).itertuples()))
    national_roads(national, variant)
    return counts, width_meta


def difficulty_count(key):
    """走りにくさの順位表の区間の数。計算していなければ None。"""
    path = OUT / key / "difficulty.json"
    return json.loads(path.read_text(encoding="utf-8")).get("segments") if path.exists() else None


def national_difficulty():
    """走りにくさの、全国の上位 NATIONAL_TOP 区間と、その区間に沿う区切りの線を書き出す。区間がなければ False。

    出力: data/out/national_difficulty.geojson、national_roads_difficulty.pmtiles
    """
    frames = []
    for key, pref in PREFECTURES.items():
        path = OUT / key / "segments_difficulty.geojson"
        if not path.exists():
            continue
        segments = gpd.read_file(path)
        if segments.empty:
            continue
        segments["pref"], segments["pref_name"], segments["pref_rank"] = key, pref["name"], segments["rank"]
        frames.append(segments)
    if not frames:
        return False
    top = pd.concat(frames, ignore_index=True).sort_values("peak", ascending=False, kind="stable").head(NATIONAL_TOP).reset_index(drop=True)
    top["rank"] = np.arange(1, len(top) + 1)
    # カーブ（酔い道）の、全国の上位での順位（入っていなければ空）
    curve = gpd.read_file(OUT / "national.geojson", ignore_geometry=True) if (OUT / "national.geojson").exists() else None
    lookup = {} if curve is None else {(row.pref, row.pref_rank): row.rank for row in curve.itertuples()}
    top["rank_dose"] = pd.array([lookup.get((pref, int(rank))) if pd.notna(rank) else None for pref, rank in zip(top["pref"], top["rank_dose"])], dtype="Int64")
    top.to_file(OUT / "national_difficulty.geojson", driver="GeoJSON", COORDINATE_PRECISION=6)
    print(f"走りにくさの全国の順位表: {len(top)} 区間。上位 5: " + "、".join(f"{r.pref_name} {r.name}（{r.peak:.2f}）" for r in top.head(5).itertuples()))
    print("  都道府県ごとの数: " + "、".join(f"{name} {count}" for name, count in top["pref_name"].value_counts().items()))

    # 上位の区間に沿う区切りの線を、都道府県ごとのタイルから集める（タイルの線は、タイルの境目で切れているが、表示には差し支えない）
    tiles = importlib.import_module("07_tiles")
    parts = []
    for key in sorted(set(top["pref"]), key=list(PREFECTURES).index):
        epsg = PREFECTURES[key]["epsg"]
        pieces = pyogrio.read_dataframe(OUT / key / "roads_difficulty.pmtiles").to_crs(epsg)
        lines = pieces.geometry.to_numpy()
        tree = shapely.STRtree(lines)
        keep = np.zeros(len(pieces), dtype=bool)
        for segment in top[top["pref"] == key].geometry.to_crs(epsg):
            area = segment.buffer(ALONG_M)
            near = tree.query(area, predicate="intersects")
            keep[near[shapely.length(shapely.intersection(lines[near], area)) >= ALONG_SHARE * shapely.length(lines[near])]] = True
        pieces["pref"] = key
        parts.append(pieces[keep].to_crs(4326))
    roads = pd.concat(parts, ignore_index=True).drop(columns=["mvt_id", "id"], errors="ignore")
    tiles.write_tiles(gpd.GeoDataFrame(roads, geometry="geometry", crs=4326), OUT / "national_roads_difficulty.pmtiles")
    return True


def main():
    counts, width_meta = national_ranking()
    # 未舗装と記録された道も含めた計算（pipeline/run_unpaved.sh）。1つでもあれば、全国の順位も作る
    unpaved = {}
    if any((OUT / key / "segments_unpaved.geojson").exists() for key in PREFECTURES):
        unpaved, _ = national_ranking("_unpaved")
    prefectures = [
        {
            "key": key, "name": PREFECTURES[key]["name"], "bounds": road_bounds(key),
            "segments": count.get("", 0), "segments_lane": count.get("_lane"),
            # 未舗装を含める計算があるか（未舗装と記録された道がある都道府県だけ）
            "unpaved": bool(unpaved.get(key, {}).get("variant")),
            # 走りにくさの計算があるか（09_difficulty.py を実行した都道府県だけ）と、その順位表の区間の数
            "difficulty": difficulty_count(key),
        }
        for key, count in counts.items()
    ]

    catalog = {"national_difficulty": national_difficulty(), "national_top": NATIONAL_TOP, "national_unpaved": bool(unpaved), "width": width_meta, "prefectures": prefectures}
    (OUT / "prefectures.json").write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"都道府県: {len(prefectures)} 個。書き出しました: {OUT / 'prefectures.json'}")


if __name__ == "__main__":
    main()
