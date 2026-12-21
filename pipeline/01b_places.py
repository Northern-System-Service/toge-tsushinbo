"""区間の名前付けに使う、峠の地点と市町村の範囲を抜き出す。

実行: .venv/bin/python pipeline/01b_places.py（01_extract.py のあと）
出力: data/work/<県>/passes.gpkg（峠の点）、municipalities.gpkg（市町村の面）
"""


import geopandas as gpd
import osmium
import shapely

from config import SOURCE, WORK

MARGIN_DEG = 0.05  # 県境の外側も少し含める（約 5 km）


def read_passes(source, area):
    """峠の地点（mountain_pass=yes の点）を読む。"""
    rows = []
    processor = osmium.FileProcessor(str(source), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("mountain_pass"))
    for obj in processor:
        if obj.tags.get("mountain_pass") != "yes" or not obj.tags.get("name"):
            continue
        point = shapely.Point(obj.location.lon, obj.location.lat)
        if area.contains(point):
            rows.append({"name": obj.tags.get("name"), "ele": obj.tags.get("ele"), "geometry": point})
    return gpd.GeoDataFrame(rows, columns=["name", "ele", "geometry"], crs=4326)


def read_municipalities(source, area):
    """市町村の範囲（admin_level=7 の行政界）を読む。"""
    wkb = osmium.geom.WKBFactory()
    level = osmium.filter.TagFilter(("admin_level", "7"))
    rows = []
    for obj in osmium.FileProcessor(str(source)).with_areas(level).with_filter(level):
        if not obj.is_area() or obj.tags.get("boundary") != "administrative" or not obj.tags.get("name"):
            continue
        try:
            polygon = shapely.from_wkb(wkb.create_multipolygon(obj))
        except RuntimeError:
            continue
        if area.intersects(polygon):
            # 名前に「市・町・村・区」が付いていない市町村（箱根の「箱根町」など）は、正式な名前を使う
            name = obj.tags.get("name")
            if not name.endswith(("市", "町", "村", "区")):
                name = obj.tags.get("official_name:ja") or obj.tags.get("official_name") or name
            rows.append({"name": name, "geometry": polygon})
    return gpd.GeoDataFrame(rows, columns=["name", "geometry"], crs=4326)


def main():
    work = WORK
    area = gpd.read_file(work / "boundary.gpkg").geometry.iloc[0].buffer(MARGIN_DEG)
    shapely.prepare(area)

    passes = read_passes(SOURCE, area)
    passes.to_file(work / "passes.gpkg")
    print(f"峠の地点: {len(passes)} 個")
    print("、".join(passes["name"].head(30)))

    municipalities = read_municipalities(SOURCE, area)
    municipalities.to_file(work / "municipalities.gpkg")
    print(f"市町村: {len(municipalities)} 個")


if __name__ == "__main__":
    main()
