"""地図に描く県境の線を作る（隣の都道府県と接している線だけ。海岸線は含めない）。

実行: .venv/bin/python pipeline/10_borders.py（01_extract.py のあと。都道府県の境界 data/work/<県>/boundary.gpkg を使う）
出力: data/out/pref_borders.geojson（県境の線。属性 a、b は、接している 2 つの都道府県の名前）

都道府県の境界は OpenStreetMap の行政界なので、隣どうしの境界の線は、ほぼ重なっている。
片方の境界の線のうち、もう片方の範囲の TOLERANCE_M 以内にある部分を、2 つの県の県境とする。
OpenStreetMap の行政界は海の上まで引かれている所（東京湾など）があるので、陸地（Natural Earth 1:1,000 万。
パブリックドメイン。data/raw/natural_earth/）を LAND_BUFFER_M 広げた範囲で切り取り、海の上の線を除く。
"""

import itertools

import geopandas as gpd
import shapely

from config import PREFECTURES, ROOT

OUT = ROOT / "data" / "out"  # 全国で 1 つのファイル（config.OUT は都道府県ごとの置き場所なので使わない）

TOLERANCE_M = 50.0  # 境界の線のわずかなずれを許す距離 [m]
SIMPLIFY_M = 20.0  # 地図に描くための単純化 [m]
LAND_BUFFER_M = 300.0  # 陸地を広げる距離 [m]（陸地のデータは粗いので、海岸の近くの県境が欠けないように）
CRS = 6933  # 面積の等しい図法（日本全体で、メートルの距離を大まかに扱うため）


def land(bounds):
    """日本の周りの陸地（大きな陸地と小さな島）を、LAND_BUFFER_M 広げた形で返す。"""
    parts = []
    for name in ("ne_10m_land", "ne_10m_minor_islands"):
        path = ROOT / "data" / "raw" / "natural_earth" / name / f"{name}.shp"
        parts.append(gpd.read_file(path, bbox=bounds).to_crs(CRS))
    shape = shapely.union_all(list(gpd.pd.concat(parts).geometry))
    return shape.buffer(LAND_BUFFER_M)


def main():
    shapes = {}
    for key, pref in PREFECTURES.items():
        path = ROOT / "data" / "work" / key / "boundary.gpkg"
        if path.exists():
            shapes[pref["name"]] = gpd.read_file(path).to_crs(CRS).geometry.union_all()
    rows = []
    for (a, ga), (b, gb) in itertools.combinations(shapes.items(), 2):
        if not ga.buffer(TOLERANCE_M).intersects(gb):
            continue
        line = shapely.intersection(ga.boundary, gb.buffer(TOLERANCE_M))
        line = shapely.line_merge(shapely.union_all([g for g in getattr(line, "geoms", [line]) if g.geom_type in ("LineString", "MultiLineString")]))
        if line.is_empty or line.length < 100:
            continue
        rows.append({"a": a, "b": b, "geometry": line})
    if not rows:  # 隣り合う県がまだ計算されていない（1 県だけ計算したときなど）。空の線を書く
        (OUT / "pref_borders.geojson").write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
        print("隣り合う県がないので、県境は空です")
        return
    # 海の上の線を除く
    japan = gpd.GeoSeries(list(shapes.values()), crs=CRS).to_crs(4326).total_bounds
    ground = land(tuple(japan))
    sea_km = 0.0
    for row in rows:
        on_land = shapely.intersection(row["geometry"], ground)
        sea_km += (row["geometry"].length - on_land.length) / 1000
        row["geometry"] = on_land.simplify(SIMPLIFY_M)
    rows = [row for row in rows if not row["geometry"].is_empty and row["geometry"].length >= 100]
    print(f"海の上として除いた線: {sea_km:.0f} km")
    borders = gpd.GeoDataFrame(rows, crs=CRS).to_crs(4326)
    borders.to_file(OUT / "pref_borders.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    km = gpd.GeoDataFrame(rows, crs=CRS).length.sum() / 1000
    size = (OUT / "pref_borders.geojson").stat().st_size / 1e6
    print(f"県境: {len(borders)} 組（{km:.0f} km、{size:.1f} MB）。書き出しました: {OUT / 'pref_borders.geojson'}")


if __name__ == "__main__":
    main()
