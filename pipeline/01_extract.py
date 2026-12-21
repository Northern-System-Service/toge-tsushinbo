"""地方のデータから、1つの県の国道と県道、有料の観光道路を抜き出す。

実行: PREF=gunma .venv/bin/python pipeline/01_extract.py（県は config.py に登録したもの）
出力: data/work/<県>/boundary.gpkg（県の範囲）、roads.gpkg（道路、緯度経度）
"""

import sys

import geopandas as gpd
import osmium
import shapely

from config import CODE, NAME as PREFECTURE, SOURCE, WORK

HIGHWAYS = ("trunk", "primary", "secondary")
# 国道でも県道でもない有料道路（「◯◯スカイライン」など）は、tertiary として描かれている。
# 有料の記録（toll=yes）があるものだけを、あわせて対象にする。
TOLL_HIGHWAYS = ("tertiary",)
TAGS = (
    "highway", "ref", "name", "maxspeed", "oneway", "junction", "lanes", "width", "tunnel", "bridge",
    "surface", "access", "motor_vehicle", "vehicle",  # 車が通れるかどうかの判定に使う
    "toll",
)


def read_boundary(source, name):
    """県の範囲を、行政界（admin_level=4）の面として読む。"""
    wkb = osmium.geom.WKBFactory()
    processor = (
        osmium.FileProcessor(str(source))
        .with_areas(osmium.filter.TagFilter(("admin_level", "4")))
        .with_filter(osmium.filter.TagFilter(("admin_level", "4")))
    )
    for obj in processor:
        if obj.is_area() and obj.tags.get("name") == name and obj.tags.get("boundary") == "administrative":
            return shapely.from_wkb(wkb.create_multipolygon(obj))
    return None


def read_boundary_from_municipalities(source, code):
    """県の範囲を、市区町村（admin_level=7）の面を合わせて作る。

    地方のデータの外まで県の範囲が続く場合（東京都の遠い離島など）は、県の行政界が途中で切れていて、
    面として読めない。そのときに使う。市区町村は、ref（全国地方公共団体コード）の頭 2 桁で県を見分ける。
    """
    wkb = osmium.geom.WKBFactory()
    level = osmium.filter.TagFilter(("admin_level", "7"))
    areas = []
    for obj in osmium.FileProcessor(str(source)).with_areas(level).with_filter(level):
        ref = obj.tags.get("ref") or ""
        if not obj.is_area() or obj.tags.get("boundary") != "administrative" or not (ref.startswith(code) and len(ref) in (5, 6)):
            continue
        try:
            areas.append(shapely.from_wkb(wkb.create_multipolygon(obj)))
        except RuntimeError:
            continue
    return (shapely.union_all(areas), len(areas)) if areas else (None, 0)


def read_roads(source, boundary):
    """対象の種類の道路を読み、県の範囲にかかるものだけを残す。"""
    wkb = osmium.geom.WKBFactory()
    shapely.prepare(boundary)
    rows = []
    processor = (
        osmium.FileProcessor(str(source))
        .with_locations()
        .with_filter(osmium.filter.KeyFilter("highway"))
    )
    for obj in processor:
        if not obj.is_way():
            continue
        highway = obj.tags.get("highway")
        if highway not in HIGHWAYS and not (highway in TOLL_HIGHWAYS and obj.tags.get("toll") == "yes"):
            continue
        try:
            line = shapely.from_wkb(wkb.create_linestring(obj))
        except (RuntimeError, osmium.InvalidLocationError):
            continue
        if not boundary.intersects(line):
            continue
        row = {tag: obj.tags.get(tag) for tag in TAGS}
        row["osm_id"] = obj.id
        row["geometry"] = line
        rows.append(row)
    return gpd.GeoDataFrame(rows, crs=4326)


def main():
    if not SOURCE.exists():
        sys.exit(f"{SOURCE} がありません")
    work = WORK

    boundary = read_boundary(SOURCE, PREFECTURE)
    if boundary is None:
        boundary, count = read_boundary_from_municipalities(SOURCE, CODE)
        if boundary is None:
            sys.exit(f"{PREFECTURE} の範囲が見つかりません")
        print(f"{PREFECTURE} の行政界が面として読めないので、市区町村 {count} 個の範囲を合わせて使います")
    gpd.GeoDataFrame({"name": [PREFECTURE]}, geometry=[boundary], crs=4326).to_file(work / "boundary.gpkg")
    print(f"{PREFECTURE} の範囲: {boundary.bounds}")

    roads = read_roads(SOURCE, boundary)
    roads.to_file(work / "roads.gpkg")
    print(f"道路の線: {len(roads)} 本")
    print(roads["highway"].value_counts().to_string())


if __name__ == "__main__":
    main()
