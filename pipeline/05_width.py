"""国土数値情報「道路データ」から、道の幅の区分を取り、区切りと区間に付ける。

実行: PREF=gunma .venv/bin/python pipeline/05_width.py（04_segments.py のあと。順位表を作り直したら、これも実行し直す）
出力: data/out/<県>/width.json

道の線は OpenStreetMap のものをそのまま使い、国土数値情報からは「幅の区分」だけを取る。
区切りと区間の幅は width.json に書き出す。地図の線（07_tiles.py）と全国の順位表（06_catalog.py）には、幅の区分を項目として入れる。
ダウンロードしたファイルは data/raw/ksj_n13/ に置く（大きいので配らない）。

出典: 「国土数値情報（道路データ）」（国土交通省） https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N13-2024.html
      2024年（令和6年）9月時点。CC BY 4.0。
"""

import fcntl
import json
import math
import shutil
import urllib.error
import urllib.request
import zipfile

import geopandas as gpd
import numpy as np
import pyogrio
import pyproj
import shapely

from config import EPSG, OUT, ROOT, UNPAVED, VARIANT, WORK

SOURCE_PAGE = "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N13-2024.html"
ZIP_URL = "https://nlftp.mlit.go.jp/ksj/gml/data/N13/N13-24/N13-24_{mesh}_GEOJSON.zip"
CACHE = ROOT / "data/raw/ksj_n13"
MATCH_M = 15.0  # OpenStreetMap の線からこの距離以内にある国土数値情報の線を、同じ道とみなす
INSIDE_SHARE = 0.6  # 国土数値情報の線の長さのうち、この割合以上が対象の道の近くにあれば採用する（交差する別の道を除くため）
KNOWN_SHARE = 0.5  # 区切りの長さのこの割合以上に幅がわかる線がなければ、「不明」とする
SUFFIXES = ("", "_lane")  # 幅を付ける順位表（制限速度の記録を使う設定と、車線の数で速度を調整する設定）

# 幅の区分（N13_006。1: 3m未満、2: 3m-5.5m未満、3: 5.5m-13m未満、4: 13m-19.5m未満、5: 19.5m以上、6: 不明）と、
# 出力に使う番号。13 m 以上は1つにまとめる。0 は不明
CLASSES = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 4}
LABELS = {1: "3 m 未満", 2: "3〜5.5 m", 3: "5.5〜13 m", 4: "13 m 以上"}
NORMAL_ROAD = "1"  # 種別（N13_002）が通常部の線だけを使う。庭園路、徒歩道、石段は使わない


def meshes_along(lines, crs):
    """線がかかる区画（1次メッシュ。緯度 40 分 × 経度 1 度）の番号を返す。"""
    to_lonlat = pyproj.Transformer.from_crs(crs, 4326, always_xy=True)
    xy = shapely.get_coordinates(np.asarray(lines))
    lon, lat = to_lonlat.transform(xy[:, 0], xy[:, 1])
    return sorted({f"{math.floor(b * 1.5):02d}{math.floor(a - 100):02d}" for a, b in zip(lon, lat)})


def download(mesh):
    """区画のファイルを用意して、その場所を返す。その区画にデータがなければ None。

    ダウンロードした GeoJSON は 1 区画で数百 MB あるので、使う線（通常部で、幅の区分がある線）と
    幅の区分だけを残した小さいファイル（slim/N13-24_<区画>.gpkg）に直して、そちらを読む。
    いくつかの県を同時に計算しても壊れないよう、区画ごとに鍵をかける。
    """
    slim = CACHE / "slim" / f"N13-24_{mesh}.gpkg"
    empty = CACHE / "slim" / f"N13-24_{mesh}.none"  # データがない区画の印
    slim.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE / "slim" / f"{mesh}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if slim.exists():
            return slim
        if empty.exists():
            return None
        folder = CACHE / f"N13-24_{mesh}_GEOJSON"
        geojson = folder / f"N13-24_{mesh}.geojson"
        downloaded = not geojson.exists()
        if downloaded:
            archive = CACHE / f"N13-24_{mesh}_GEOJSON.zip"
            request = urllib.request.Request(ZIP_URL.format(mesh=mesh), headers={"User-Agent": "Mozilla/5.0 (sick-roads)"})
            try:
                with urllib.request.urlopen(request, timeout=600) as response, open(archive, "wb") as f:
                    shutil.copyfileobj(response, f)
            except urllib.error.HTTPError as error:
                if error.code == 404:  # 海だけの区画など
                    empty.touch()
                    return None
                raise
            with zipfile.ZipFile(archive) as z:
                z.extractall(CACHE)
            archive.unlink()
        if not geojson.exists():
            empty.touch()
            return None
        frame = pyogrio.read_dataframe(geojson, columns=["N13_002", "N13_006"])
        frame = frame[(frame["N13_002"] == NORMAL_ROAD) & frame["N13_006"].isin(CLASSES)]
        frame = gpd.GeoDataFrame({"code": frame["N13_006"].map(CLASSES).astype(int)}, geometry=frame.geometry, crs=frame.crs)
        part = slim.with_suffix(".part.gpkg")
        frame.to_file(part, driver="GPKG")
        part.rename(slim)
        if downloaded:  # 大きいので、今回ダウンロードした分は消す（また取れる）
            shutil.rmtree(folder)
        return slim


def load_width_lines(meshes, pieces):
    """区画のファイルから、対象の道の近くにある、幅の区分がある線を読む（メートルの座標にする）。

    1つの区画に数十万本の線があるので、区画ごとに、対象の道の範囲だけを読み、対象の道の近くの線だけを残す。
    """
    piece_lines = pieces.geometry.to_numpy()
    piece_tree = shapely.STRtree(piece_lines)
    piece_areas = shapely.buffer(piece_lines, MATCH_M)
    lines, classes = [np.empty(0, dtype=object)], [np.empty(0, dtype=int)]
    for mesh in meshes:
        path = download(mesh)
        if path is None:
            print(f"  区画 {mesh}: データなし")
            continue
        crs = pyogrio.read_info(path)["crs"]
        bounds = tuple(pieces.to_crs(crs).total_bounds + np.array([-0.01, -0.01, 0.01, 0.01]))
        frame = pyogrio.read_dataframe(path, bbox=bounds).to_crs(EPSG)
        geometry = frame.geometry.to_numpy()
        # 対象の道に沿っている線だけを残す。線の長さの INSIDE_SHARE 以上が、対象の道から MATCH_M 以内にあること。
        # 国土数値情報の線は長いものがあるので、500 m の区切り1つではなく、対象の道の全体に対して判定する
        hits = piece_tree.query(geometry, predicate="dwithin", distance=MATCH_M)
        keep = []
        for i in np.unique(hits[0]):
            area = shapely.union_all(piece_areas[hits[1][hits[0] == i]])
            if geometry[i].intersection(area).length >= INSIDE_SHARE * geometry[i].length:
                keep.append(i)
        lines.append(geometry[keep])
        classes.append(frame["code"].to_numpy()[keep])
        print(f"  区画 {mesh}: 範囲の中の {len(frame)} 本のうち、対象の道に沿う線は {len(keep)} 本")
    return np.concatenate(lines), np.concatenate(classes)


def prefecture_width_lines(merged):
    """この県の対象の道（つないだ線）に沿う、幅の区分がある線を返す。

    読むのに時間がかかるので、結果を data/work/<県>/width_lines.gpkg に置き、つないだ線より新しければ使い回す。
    """
    cache = WORK / f"width_lines{VARIANT}.gpkg"
    if cache.exists() and cache.stat().st_mtime > (WORK / f"merged{VARIANT}.gpkg").stat().st_mtime:
        frame = gpd.read_file(cache)
        return frame.geometry.to_numpy(), frame["code"].to_numpy()
    meshes = meshes_along(merged.geometry, merged.crs)
    print(f"区画: {len(meshes)} 個（{'、'.join(meshes)}）")
    lines, codes = load_width_lines(meshes, merged)
    part = WORK / f"width_lines{VARIANT}.part.gpkg"  # 途中で止まっても、書きかけを使い回さないよう、できてから名前を変える
    gpd.GeoDataFrame({"code": codes.astype(int)}, geometry=lines, crs=EPSG).to_file(part, driver="GPKG")
    part.replace(cache)
    return lines, codes


def width_km(line, tree, width_lines, codes):
    """線に重なる国土数値情報の線の長さ [km] を、幅の区分ごとに返す。{番号: km}。0 は幅がわからなかった長さ。"""
    area = line.buffer(MATCH_M)
    km = {code: 0.0 for code in LABELS}
    for i in tree.query(area, predicate="intersects"):
        km[codes[i]] += width_lines[i].intersection(area).length / 1000.0
    # 上下線が別々に描かれた道などでは、重なる長さが線の長さを超える。超えた分は割合で縮める
    total, length = sum(km.values()), line.length / 1000.0
    if total > length:
        km = {code: value * length / total for code, value in km.items()}
    km[0] = max(length - sum(km.values()), 0.0)
    return km


def main():
    pieces = gpd.read_file(WORK / f"pieces{VARIANT}.gpkg")
    if UNPAVED:  # 地図に渡すのは、未舗装の道を含む路線の区切りだけ（03_index.py と同じ並び順）
        pieces = pieces[pieces["line_unpaved"]].reset_index(drop=True)
    merged = gpd.read_file(WORK / f"merged{VARIANT}.gpkg")
    width_lines, codes = prefecture_width_lines(merged[merged.length >= 300.0])
    tree = shapely.STRtree(width_lines)
    print(f"対象の道の近くにある、幅の区分がある線: {len(width_lines)} 本")

    # 区切りごとの区分。最も長く重なる区分を採用する。幅がわかる長さが足りなければ 0（不明）
    piece_codes = []
    for line in pieces.geometry:
        km = width_km(line, tree, width_lines, codes)
        known = {code: value for code, value in km.items() if code}
        best = max(known, key=known.get) if known else 0
        piece_codes.append(best if sum(known.values()) >= KNOWN_SHARE * line.length / 1000.0 else 0)
    piece_codes = np.asarray(piece_codes)
    piece_km = pieces.length.to_numpy() / 1000.0
    print("区切りの幅の区分（長さの割合）:")
    for code, label in {0: "不明", **LABELS}.items():
        print(f"  {label}: {piece_km[piece_codes == code].sum():.0f} km（{piece_km[piece_codes == code].sum() / piece_km.sum():.1%}）")

    # 順位表の区間ごとの、区分別の長さ
    segments = {}
    for suffix in SUFFIXES:
        if not (OUT / f"segments{suffix}{VARIANT}.geojson").exists():
            continue
        ranked = gpd.read_file(OUT / f"segments{suffix}{VARIANT}.geojson")
        if ranked.empty:  # 基準を超える区間がない県
            segments[suffix] = {}
            continue
        ranked = ranked.to_crs(EPSG)
        segments[suffix] = {
            str(row.rank): [round(width_km(row.geometry, tree, width_lines, codes)[code], 2) for code in (0, 1, 2, 3, 4)]
            for row in ranked.itertuples()
        }

    result = {
        "source": "「国土数値情報（道路データ）」（国土交通省）を加工して作成",
        "source_url": SOURCE_PAGE,
        "source_date": "2024年9月時点",
        "license": "CC BY 4.0",
        "labels": {str(code): label for code, label in LABELS.items()},
        "pieces": piece_codes.tolist(),  # roads.geojson（未舗装を含める計算では roads_unpaved.geojson）の並び順と同じ。0 は不明
        "segments": segments,  # {順位表の接尾辞: {順位: [不明, 3 m 未満, 3〜5.5 m, 5.5〜13 m, 13 m 以上] の km}}
    }
    (OUT / f"width{VARIANT}.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出しました: {OUT / f'width{VARIANT}.json'}")


if __name__ == "__main__":
    main()
