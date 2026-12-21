"""細切れの道路の線を、路線番号と道路種別ごとにつなぐ。

実行: .venv/bin/python pipeline/02_merge.py
入力: data/work/<県>/roads.gpkg
出力: data/work/<県>/merged.gpkg（メートル単位の座標）
"""


import geopandas as gpd
import numpy as np
import shapely

import geometry as g

import sys

from config import EPSG, ROAD_LABEL, UNPAVED, VARIANT, WORK

NO_REF = "(番号なし)"


def merge_by_ref(roads):
    roads = roads.copy()
    # 国道でも県道でもない有料道路は、路線番号の代わりに、道の名前でまとめる
    toll = ~roads["highway"].isin(("trunk", "primary", "secondary"))
    roads.loc[toll, "ref"] = roads.loc[toll, "name"].fillna("名前のない有料道路").str.replace(";", "・")
    roads["ref"] = roads["ref"].fillna(NO_REF).str.split(";")
    roads = roads.explode("ref").reset_index(drop=True)
    roads["ref"] = roads["ref"].str.strip()
    roads["road_class"] = roads["highway"].map(lambda h: {"trunk": "国道", "primary": ROAD_LABEL, "secondary": ROAD_LABEL}.get(h, g.TOLL_ROAD))

    mixed = roads.groupby("ref")["road_class"].nunique()
    mixed_refs = mixed[mixed > 1].index
    print(f"国道・県道が混在する路線番号: {len(mixed_refs)} 件（{', '.join(mixed_refs)}）")
    for ref in mixed_refs:
        group = roads[roads["ref"] == ref]
        # 番号だけでつないだ線（ひと続きの道）ごとに見る。1本の中に国道と県道が混ざっていれば、
        # 途中で種別を変える道とみなし、その1本だけを長いほうの種別にそろえる。
        # 同じ番号でも、つながっていない離れた道の種別は変えない。
        together = shapely.get_parts(shapely.line_merge(shapely.multilinestrings(list(group.geometry))))
        owner = shapely.STRtree(together).nearest(group.geometry.interpolate(0.5, normalized=True).to_numpy())
        changed = 0
        for part in np.unique(owner):
            members = group[owner == part]
            if members["road_class"].nunique() > 1:
                major = members.groupby("road_class")["geometry"].apply(lambda lines: lines.length.sum()).idxmax()
                roads.loc[members.index, "road_class"] = major
                changed += 1
                print(f"  {ref}: 途中で種別を変える道 {together[part].length / 1000:.1f} km を「{major}」としてまとめる")
        if not changed:
            print(f"  {ref}: 国道と県道は別の道（種別ごとにまとめる）")

    rows = []
    for (ref, road_class), group in roads.groupby(["ref", "road_class"]):
        lines = shapely.line_merge(shapely.multilinestrings(list(group.geometry)))
        parts = lines.geoms if lines.geom_type == "MultiLineString" else [lines]
        # 路線の中で最も多い種類を、その路線の種類とする
        highway = group["highway"].mode().iloc[0]
        for part in parts:
            rows.append({"ref": ref, "road_class": road_class, "highway": highway, "length_m": part.length, "geometry": part})
    return gpd.GeoDataFrame(rows, crs=roads.crs)


def clip_line(line, area):
    """線のうち、area（県の範囲）の中にある部分を、線のリストで返す。

    shapely の intersection は、自分自身と交わる線（ループ橋など）を交点で切ってしまう。
    ここでは頂点の並びをたどり、県境をまたぐ線分だけを県境で切る。
    """
    if shapely.covered_by(line, area):
        return [line]
    xy = shapely.get_coordinates(line)
    inside = shapely.contains_xy(area, xy[:, 0], xy[:, 1])
    border = area.boundary

    def crossing(k):
        """k 番目と k+1 番目の頂点の間で、県境と交わる点（内側の頂点に最も近いもの）。"""
        points = shapely.get_coordinates(shapely.LineString(xy[k : k + 2]).intersection(border))
        if len(points) == 0:
            return None
        anchor = xy[k] if inside[k] else xy[k + 1]
        return points[np.argmin(np.hypot(*(points - anchor).T))]

    parts, current = [], []
    for k in range(len(xy) - 1):
        if inside[k] and inside[k + 1]:
            current = current or [xy[k]]
            current.append(xy[k + 1])
            continue
        if inside[k] != inside[k + 1]:
            point = crossing(k)
            if inside[k]:  # 県の外へ出る
                current = current or [xy[k]]
                if point is not None:
                    current.append(point)
            else:  # 県の中へ入る
                current = [xy[k + 1]] if point is None else [point, xy[k + 1]]
                continue
        if len(current) >= 2:
            parts.append(shapely.LineString(current))
        current = []
    if len(current) >= 2:
        parts.append(shapely.LineString(current))
    return [part for part in parts if part.length > 0]


def clip_to_prefecture(merged, area):
    """つないだ線を県境で切り、県の中の部分だけを残す。"""
    shapely.prepare(area)
    rows = []
    for row in merged.itertuples(index=False):
        for part in clip_line(row.geometry, area):
            rows.append({**row._asdict(), "length_m": part.length, "geometry": part})
    return gpd.GeoDataFrame(rows, crs=merged.crs)


def main():
    roads = gpd.read_file(WORK / "roads.gpkg").to_crs(EPSG)
    roads = roads[roads["junction"].isna()]  # 環状交差点などを外す

    roads, excluded = g.drop_not_drivable(roads, keep_unpaved=UNPAVED)
    if UNPAVED:
        print(f"未舗装と記録された道（含める）: {roads['unpaved'].sum()} 本、{roads[roads['unpaved']].length.sum() / 1000:.1f} km")
        if not roads["unpaved"].any():
            print("未舗装と記録された道がないので、未舗装を含める計算は作りません")
            sys.exit(3)
    print(f"車が通れない道として除いた線: {len(excluded)} 本、{excluded.length.sum() / 1000:.1f} km")
    for reason, label in (("no_access", "通行不可・関係者のみ"), ("unpaved", "未舗装")):
        part = excluded[excluded["not_drivable"] == reason]
        refs = "、".join(sorted(set(part["ref"].dropna())))
        print(f"  {label}: {part.length.sum() / 1000:.1f} km（路線番号 {refs or 'なし'}）")

    total_km = roads.length.sum() / 1000
    no_ref_km = roads[roads["ref"].isna()].length.sum() / 1000
    print(f"元の線: {len(roads)} 本、{total_km:.0f} km")
    print(f"路線番号のない線: {no_ref_km:.0f} km（{no_ref_km / total_km:.1%}）")
    for tag in ("maxspeed", "lanes", "width", "oneway"):
        km = roads[roads[tag].notna()].length.sum() / 1000
        print(f"{tag} の記録がある線: {km:.0f} km（{km / total_km:.1%}）")

    merged = merge_by_ref(roads)
    whole_km = merged.length.sum() / 1000
    area = gpd.read_file(WORK / "boundary.gpkg").to_crs(EPSG).union_all()
    count = len(merged)
    merged = clip_to_prefecture(merged, area)
    print(f"県境で切った: {count} 本 → {len(merged)} 本。県の外の {whole_km - merged.length.sum() / 1000:.1f} km を除いた")
    merged.to_file(WORK / f"merged{VARIANT}.gpkg")
    print(f"つないだ線: {len(merged)} 本、{merged.length.sum() / 1000:.0f} km（重複区間を含む）")
    print("長さの分布 [m]:")
    print(merged["length_m"].describe().round(0).to_string())


if __name__ == "__main__":
    main()
