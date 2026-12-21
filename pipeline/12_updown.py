"""酔い道の順位表の区間ごとに、アップダウンの指数「勾配の揺らぎ」を計算する（試作）。

実行: PREF=gunma .venv/bin/python pipeline/12_updown.py（04_segments.py のあと）
出力: data/out/<県>/updown.json … 順位表（segments.geojson、segments_lane.geojson、それぞれの _unpaved）の区間ごとの値

勾配の揺らぎ（g、%）: 区間の線に沿って 10 m ごとに道の高さを読み、200 m（UPDOWN_DEM=5m のときは 100 m）でならした勾配が、1 km の移動平均の勾配から
どれだけ外れるか（RMS）。勾配が一定の坂なら 0 に近く、上り下りが繰り返すと大きくなる（3 度＝約 5% の上り下りを 500 m ごとに
繰り返すと約 4.4%）。地図のページの設定「アップダウン（試作）」の「順位の値 × アップダウン」では、順位の値 ×（1 ＋ g ÷ 5）で並べ、
「アップダウンの順」では g の大きい順に並べる。
UPDOWN_DEM=5m で計算したときは、10 m の標高の点が 1 割以上ある区間を、画面と全国の順位表では使わない（13_updown_all.py の MAX_SHARE10）。

高さ: 国土地理院の標高タイル（既定は 10 m の dem だけ。UPDOWN_DEM=5m で 5 m の dem5a → dem5b → 10 m の dem）を、まわり 4 点から内挿。橋とトンネル（OpenStreetMap の記録）は、
前後の高さでつなぐ。100 m の勾配が 15% を超える所は、標高の誤差とみなして前後でつなぐ。
標高のデータは、DEM_FORMAT=png では、手元にダウンロードした標高PNG（data/raw/gsi_dem_png。pngdem.py で読む）を読み、
通信しない。既定（DEM_FORMAT=txt）は、自動で取得する読み方（標高タイルのテキスト形式を国土地理院のサーバーから読み、data/raw/gsi_dem に置く）になる。
出典: 地理院タイル（標高タイル（基盤地図情報数値標高モデル））を加工して作成。区間ごとの集計値だけを書き出し、標高の値は入れない。

評価のため、決めの値を変えた値（ならす長さ 50・200 m、大きな流れ 500・2000 m）、細かい上り下り（s）、切り替わりの回数（n）、
10 m の標高を使った点の割合、橋・トンネルの割合も書く。
"""

import json
import math
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import numpy as np
import shapely
from scipy.ndimage import uniform_filter1d

from pngdem import read_dem_png
from config import EPSG, NAME, OUT, ROOT, WORK

CACHE = ROOT / "data/raw/gsi_dem"
# 標高の読み方。"png": 手元にダウンロードした標高PNG（data/raw/gsi_dem_png/<種類>_png/<z>/<x>/<y>.png）を読む。
# 通信はしない。"txt": 標高タイルのテキスト形式をサーバーから読み、data/raw/gsi_dem に置く。
DEM_FORMAT = os.environ.get("DEM_FORMAT", "txt")
PNG_CACHE = ROOT / "data/raw/gsi_dem_png"
TILE_URL = "https://cyberjapandata.gsi.go.jp/xyz/{kind}/{z}/{x}/{y}.txt"
# 使う標高。"10m": 全区間を 10 m の標高（DEM10B、ズーム 14）だけで計算する（全国に整備されているので、
# 区間ごとに条件がそろう）。"5m": 5 m（dem5a → dem5b）を優先し、なければ 10 m（10 m が多い区間はあとで外す）
UPDOWN_DEM = os.environ.get("UPDOWN_DEM", "10m")
SOURCES = (("dem", 14, 10),) if UPDOWN_DEM == "10m" else (("dem5a", 15, 5), ("dem5b", 15, 5), ("dem", 14, 10))  # 種類、ズーム、格子の大きさ [m]
DOWNLOAD_THREADS = 3  # 国土地理院のサーバーに負担をかけないよう、同時に読む数を絞る
STEP = 10.0  # 高さを読む間隔 [m]
# 勾配を出す前に高さをならす長さ。10 m の標高では 200 m（試算で、5 m の標高・100 m との順番の相関がいちばん高く
# （100 m 0.58、150 m 0.62、200 m 0.64、300 m 0.59）、値の大きさもそろう（10 m ÷ 5 m の中央値 1.03）
SMOOTH_M = 200.0 if UPDOWN_DEM == "10m" else 100.0
TREND_M = 1000.0  # 大きな流れ（峠など）とみなす長さ
MAX_GRADE = 15.0  # これを超える勾配 [%] は、標高の誤差とみなす
MISSING_SHARE = 0.2  # 標高がない点がこの割合を超えた区間は「値なし」
VARIANTS = ("", "_lane", "_unpaved", "_lane_unpaved")


def read_png_tile(kind, z, x, y):
    """手元の標高PNGを 256×256 の配列で返す。ファイルがなければ None（その場所にデータがない）。"""
    path = PNG_CACHE / f"{kind}_png" / str(z) / str(x) / f"{y}.png"
    if not path.exists():
        return None
    return read_dem_png(path.read_bytes())


def read_tile(kind, z, x, y):
    if DEM_FORMAT == "png":
        return read_png_tile(kind, z, x, y)
    return read_txt_tile(kind, z, x, y)


def read_txt_tile(kind, z, x, y):
    """標高タイルを 256×256 の配列で返す。その場所にデータがなければ None。読んだタイルは置き場所に残す。"""
    path = CACHE / kind / str(z) / str(x) / f"{y}.npy"
    empty = path.with_suffix(".none")
    if path.exists():
        return np.load(path)
    if empty.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(TILE_URL.format(kind=kind, z=z, x=x, y=y), headers={"User-Agent": "Mozilla/5.0 (sick-roads)"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                text = response.read().decode("ascii")
            break
        except urllib.error.HTTPError as error:
            if error.code == 404:
                empty.touch()
                return None
            if attempt == 4:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(3.0 * (attempt + 1))
    values = np.array([np.nan if v == "e" else float(v) for v in text.replace("\n", ",").strip(",").split(",")], dtype=np.float32)
    if values.size != 256 * 256:
        empty.touch()
        return None
    tile = values.reshape(256, 256)
    np.save(path, tile)
    return tile


class Elevation:
    """点の標高を、標高タイルのまわり 4 点から内挿して返す。どの格子の大きさの値を使ったかも返す。"""

    def __init__(self):
        self.tiles = {}
        self.read = 0

    def load(self, keys):
        missing = [key for key in keys if key not in self.tiles]
        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            for key, tile in zip(missing, pool.map(lambda k: read_tile(*k), missing)):
                self.tiles[key] = tile
        self.read += len(missing)

    def sample(self, lon, lat, kind, z):
        n = 2**z * 256
        px = (lon + 180.0) / 360.0 * n - 0.5
        py = (1.0 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2.0 * n - 0.5
        x0, y0 = np.floor(px).astype(np.int64), np.floor(py).astype(np.int64)
        ax, ay = px - x0, py - y0
        self.load({(kind, z, int(a), int(b)) for dx in (0, 1) for dy in (0, 1) for a, b in zip(((x0 + dx) // 256).tolist(), ((y0 + dy) // 256).tolist())})
        out = np.zeros(len(lon))
        for dy in (0, 1):
            for dx in (0, 1):
                gx, gy = x0 + dx, y0 + dy
                values = np.full(len(lon), np.nan)
                for a, b in set(zip((gx // 256).tolist(), (gy // 256).tolist())):
                    tile = self.tiles[(kind, z, a, b)]
                    if tile is None:
                        continue
                    inside = (gx // 256 == a) & (gy // 256 == b)
                    values[inside] = tile[gy[inside] % 256, gx[inside] % 256]
                out += values * ((1 - ax) if dx == 0 else ax) * ((1 - ay) if dy == 0 else ay)
        return out

    def __call__(self, lon, lat):
        """点の標高 [m] と、使った格子の大きさ [m]（どれにもなければ NaN と 0）"""
        z = np.full(len(lon), np.nan)
        cell = np.zeros(len(lon))
        for kind, zoom, size in SOURCES:
            todo = np.isnan(z)
            if not todo.any():
                break
            z[todo] = self.sample(lon[todo], lat[todo], kind, zoom)
            cell[todo & ~np.isnan(z)] = size
        return z, cell


def fill(z, bad):
    """bad の点の高さを、前後の点の高さでつなぐ。"""
    if not bad.any() or (~bad).sum() < 2:
        return z
    i = np.arange(len(z))
    return np.interp(i, i[~bad], z[~bad])


def smoothed(z, smooth):
    zs = uniform_filter1d(z, max(1, int(smooth / STEP)), mode="nearest")
    grade = np.gradient(zs, STEP) * 100
    bad = np.abs(grade) > MAX_GRADE
    if bad.any():
        zs = fill(zs, np.convolve(bad.astype(float), np.ones(11), "same") > 0)
    return zs


def fluctuation(z, smooth=SMOOTH_M, trend=TREND_M):
    """勾配の揺らぎ [%]: ならした勾配の、trend の移動平均からのずれの RMS"""
    grade = np.gradient(smoothed(z, smooth), STEP) * 100
    return float(np.sqrt(np.mean((grade - uniform_filter1d(grade, max(1, int(trend / STEP)), mode="nearest")) ** 2)))


def zigzag(r, h):
    """高さの列 r の、h 以上の幅の山と谷（始まりと終わりも含む）"""
    pts = [r[0]]
    mode = 0
    hi = lo = r[0]
    for v in r[1:]:
        if mode >= 0:
            hi = max(hi, v)
            if hi - v >= h:
                if mode == 1 or hi - pts[-1] >= h:
                    pts.append(hi)
                mode, lo = -1, v
                continue
        if mode <= 0:
            lo = min(lo, v)
            if v - lo >= h:
                if mode == -1 or pts[-1] - lo >= h:
                    pts.append(lo)
                mode, hi = 1, v
    pts.append(r[-1])
    return pts


def short_undulation(z, trend=TREND_M):
    """細かい上り下り [m/km]: 大きな流れを引いた高さの、3 m 以上の上り下りの合計"""
    zs = smoothed(z, SMOOTH_M)
    r = zs - uniform_filter1d(zs, max(1, int(trend / STEP)), mode="nearest")
    return float(np.sum(np.abs(np.diff(zigzag(r, 3.0))))) / (len(z) * STEP / 1000)


def turns(z):
    """切り替わりの回数 [回/km]: 高さが 5 m 以上上がってから 5 m 以上下がる（逆も）回数"""
    return max(0, len(zigzag(smoothed(z, SMOOTH_M), 5.0)) - 2) / (len(z) * STEP / 1000)


def main():
    roads = gpd.read_file(WORK / "roads.gpkg").to_crs(EPSG)
    structure = roads[((roads.tunnel.notna()) & (roads.tunnel != "no")) | ((roads.bridge.notna()) & (roads.bridge != "no"))]
    tree = shapely.STRtree(structure.geometry.buffer(12).to_numpy()) if len(structure) else None
    elevation = Elevation()
    result, started = {}, time.time()
    for variant in VARIANTS:
        path = OUT / f"segments{variant}.geojson"
        if not path.exists():
            continue
        segments = gpd.read_file(path)
        if segments.empty:
            result[variant] = {}
            continue
        segments = segments.to_crs(EPSG)
        values = {}
        for row in segments.itertuples():
            line = row.geometry
            d = np.arange(0.0, line.length, STEP)
            pts = shapely.line_interpolate_point(line, d)
            xy = shapely.get_coordinates(pts)
            lonlat = gpd.GeoSeries(pts, crs=EPSG).to_crs(4326)
            z, cell = elevation(lonlat.x.to_numpy(), lonlat.y.to_numpy())
            struct = np.zeros(len(xy), dtype=bool)
            if tree is not None:
                hit = tree.query(pts, predicate="within")
                struct[np.unique(hit[0])] = True
            missing = float(np.isnan(z).mean())
            item = {"dem": UPDOWN_DEM, "missing": round(missing, 3), "struct": round(float(struct.mean()), 3), "share10": round(float((cell == 10).mean()), 3)}
            if missing <= MISSING_SHARE and len(z) >= 20:
                zf = fill(z, struct | np.isnan(z))
                item.update({
                    "g": round(fluctuation(zf), 2),
                    "g_s50": round(fluctuation(zf, smooth=50), 2), "g_s200": round(fluctuation(zf, smooth=200), 2),
                    "g_t500": round(fluctuation(zf, trend=500), 2), "g_t2000": round(fluctuation(zf, trend=2000), 2),
                    "g_raw": round(fluctuation(fill(z, np.isnan(z))), 2),  # 橋・トンネルをつながない場合（評価用）
                    "s": round(short_undulation(zf), 1), "n": round(turns(zf), 2),
                    "rise": round(float(np.nanmax(zf) - np.nanmin(zf))), "mean_grade": round(float(np.mean(np.abs(np.gradient(smoothed(zf, SMOOTH_M), STEP))) * 100), 2),
                })
            values[str(int(row.rank))] = item
        result[variant] = values
        done = [v for v in values.values() if "g" in v]
        print(f"{NAME} segments{variant}: {len(values)} 区間、値あり {len(done)}、勾配の揺らぎの中央値 {np.median([v['g'] for v in done]) if done else float('nan'):.2f}%")
    (OUT / "updown.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出しました: {OUT / 'updown.json'}（標高タイルを {elevation.read} 枚読んだ。{time.time() - started:.0f} 秒）")


if __name__ == "__main__":
    main()
