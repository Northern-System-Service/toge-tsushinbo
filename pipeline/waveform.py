"""つないだ線1本ぶんの、横加速度の波形を作る。03_index.py と 04_segments.py で共有する。"""

import importlib
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import shapely
from scipy.signal import butter, sosfiltfilt

import geometry as g

from config import KEY, OUT, UNPAVED, VARIANT, WORK  # noqa: F401（03、04 から使う）

# 「車線の数で速度を調整する」設定も計算するかどうか（国土数値情報の道路データが要る）。すべての都道府県で計算する
LANE_MODE = True

STEP = 10.0  # 点の間隔 [m]
DT = 0.1  # 波形の時間刻み [s]
MIN_LENGTH_M = 300.0  # これより短い線は計算しない
JUNCTION_RADIUS_M = 30.0  # 交差点の曲率を評価しない半径 [m]
A_LAT_MAX = 3.0  # 横加速度の上限 [m/s²]
# 前後方向の加速度の上限 [m/s²]。カーブの手前の減速と、出口の加速を、この値までに抑える。
# 同乗者がいる普通の運転を想定した値。交通の流れの計算（Intelligent Driver Model）で、乗用車の典型的な値と
# されているもの（加速 1.0、快適な減速 1.5。Treiber and Kesting "Traffic Flow Dynamics"）にそろえた。
# 乗客の快適性の研究で、許容の境目とされる 1.1〜1.5 m/s² とも合う。
ACCEL_MAX = 1.0  # 加速
DECEL_MAX = 1.5  # 減速
# 揺れの強さの指数で取り出す揺れの範囲 [Hz]。4〜30 秒で1往復する横揺れを中心に取り出す。
# 以前は (0.1, 0.5)（2〜10 秒）だった。これは上下の揺れのための国際規格の範囲で、
# ヘアピンカーブの続く道（速度が出ず、揺れがゆっくりになる道）を低く出していた。
# 範囲は、横方向の揺れの実験（Donohew & Griffin, 2004。0.0315〜0.25 Hz を同じ重みで扱う提案）を参考にしたが、
# その提案どおりの重み付けではない。2次のバターワース型を前後からかけるので、範囲の端（4 秒、30 秒）では
# 揺れを半分に弱める、ゆるやかなフィルタになっている。提案に近い重みで計算しても、順位はほぼ変わらない。
BAND_HZ = (1.0 / 30.0, 0.25)

# 「車線の数で速度を調整する」設定。1車線の道は、すれ違いに備えて遅く走ると仮定する。
# 値は、島根県「1.5車線的改良調査・設計マニュアル」の、車線の幅と走行速度の表による
# （2車線で幅 3 m 以上: 60、1車線で幅 3 m 以上: 50、1車線で幅 3 m 未満: 40 km/h）。
ONE_LANE_KMH = 50.0  # 1車線の道の上限の速度
# 未舗装と記録された道の上限の速度 [km/h]（未舗装を含める計算のときだけ使う）。根拠となる資料はなく、決めの値
UNPAVED_KMH = 30.0
ONE_LANE_NARROW_KMH = 40.0  # 1車線で、道の幅が 3 m 未満の道の上限の速度
WIDTH_MATCH_M = 15.0  # この距離以内にある国土数値情報の線から、道の幅の区分を取る


def load_lane_context(ctx):
    """車線の数で速度を調整するための情報を、ctx に足す。

    車線の数は、OpenStreetMap の lanes の記録を優先し、記録がなければ、国土数値情報の道の幅の区分から決める
    （幅 5.5 m 未満を1車線とみなす）。一方通行で lanes=1 の線は、上下線が別々に描かれた道の片側なので、1車線としない。
    """
    width = importlib.import_module("05_width")
    lines, codes = width.prefecture_width_lines(ctx.merged)
    ctx.width_tree, ctx.width_codes = shapely.STRtree(lines), codes
    lanes = np.array([g.positive_number(value) or np.nan for value in ctx.roads["lanes"]], dtype=float)
    oneway = ctx.roads["oneway"].isin(("yes", "-1", "1", "true")).to_numpy()
    ctx.osm_lanes = np.where(oneway & (lanes < 2), 2.0, lanes)  # 記録がなければ NaN
    return ctx


def lane_limits(raw, nearest, ctx):
    """点ごとの、車線の数による上限の速度 [km/h] と、1車線とみなしたかどうかを返す。2車線以上と、わからない道は上限なし。"""
    hit = ctx.width_tree.query_nearest(shapely.points(raw), max_distance=WIDTH_MATCH_M, all_matches=False)
    width_class = np.zeros(len(raw), dtype=int)  # 0: 不明、1: 3 m 未満、2: 3〜5.5 m、3: 5.5〜13 m、4: 13 m 以上
    width_class[hit[0]] = ctx.width_codes[hit[1]]
    lanes = ctx.osm_lanes[nearest]
    one_lane = np.where(np.isnan(lanes), np.isin(width_class, (1, 2)), lanes < 2)
    limit = np.where(one_lane, np.where(width_class == 1, ONE_LANE_NARROW_KMH, ONE_LANE_KMH), np.inf)
    return limit, one_lane


def load_context(lane=False):
    """つないだ線と、交差点・速度上限を引くための索引を読み込む。lane=True なら、車線の数の情報も読み込む。"""
    merged = gpd.read_file(WORK / f"merged{VARIANT}.gpkg")
    merged = merged[merged.length >= MIN_LENGTH_M]
    roads, _ = g.drop_not_drivable(gpd.read_file(WORK / "roads.gpkg").to_crs(merged.crs), keep_unpaved=UNPAVED)
    # 抽出した trunk/primary/secondary 同士だけの交差点。細街路との交差は分からない。
    junctions = g.junction_points(roads.geometry)
    limits, rules = zip(*(g.speed_limit(r.maxspeed) for r in roads.itertuples()))
    unpaved = roads["unpaved"].to_numpy(dtype=bool)
    limits = np.where(unpaved, np.minimum(limits, UNPAVED_KMH), limits)  # 未舗装の道は、記録があっても、低いほうを使う
    ctx = SimpleNamespace(
        merged=merged,
        roads=roads,
        junctions=junctions,
        junction_tree=shapely.STRtree(junctions),
        road_tree=shapely.STRtree(roads.geometry.to_numpy()),
        limits=np.asarray(limits),
        rules=np.asarray(rules),
        unpaved=unpaved,  # 未舗装と記録された道かどうか（未舗装を含める計算のときだけ、True がある）
        # 許可制の道（一般の車は入れないが、バスなどは通る道）かどうか
        permit=np.array([g.is_permit(r.access, r.motor_vehicle, r.vehicle) for r in roads.itertuples()], dtype=bool),
    )
    return load_lane_context(ctx) if lane else ctx


def line_waveform(line, ctx, uniform_kmh=None, lane=False):
    """1本の線の波形。点が少なすぎる線は None を返す。

    lane=True なら、1車線の道の上限の速度を下げる（制限速度の記録がある道も、低いほうを使う）。

    uniform_kmh を指定すると、制限速度の記録を使わず、全線をその上限の速度で計算する
    （記録の有無による偏りを見るための、参考の計算）。

    raw      等間隔に打ち直した点 [m]
    masked   交差点の近くで、曲率を 0 にした点
    limits   点ごとの上限の速度 [km/h]（計算に使った値）
    recorded 点ごとの、制限速度の記録による上限の速度 [km/h]（記録がなければ 60。一律の計算でも変わらない）
    tagged   上限の速度が、制限速度の記録によるものかどうか（記録がなければ 60 km/h の仮定）
    nearest  点ごとの、最も近い元の線の番号（ctx.roads の行）
    v        点ごとの速度 [m/s]
    t_point  各点の通過時刻 [s]
    t        一定刻みの時刻 [s]
    a_lat    横加速度 [m/s²]（t に対応）
    weighted BAND_HZ の範囲（4〜30 秒の周期）の成分だけを取り出した横加速度（t に対応）
    """
    raw = g.resample(line, STEP)
    if len(raw) < 3:
        return None
    masked = g.junction_mask(raw, ctx.junction_tree, JUNCTION_RADIUS_M)
    # 最寄りが複数ある共有頂点では、そのうち1本を使う。
    nearest = ctx.road_tree.nearest(shapely.points(raw))
    recorded = ctx.limits[nearest]
    limits = recorded if uniform_kmh is None else np.full(len(raw), float(uniform_kmh))
    tagged = ctx.rules[nearest] == "tagged"
    one_lane = np.zeros(len(raw), dtype=bool)
    unpaved = ctx.unpaved[nearest] if getattr(ctx, "unpaved", None) is not None else np.zeros(len(raw), dtype=bool)
    if lane:
        lane_limit, one_lane = lane_limits(raw, nearest, ctx)
        limits = np.minimum(limits, lane_limit)

    kappa = g.signed_curvature(g.smooth(raw))
    kappa[masked] = 0.0
    v = g.limit_longitudinal(g.speed_profile(kappa, limits, A_LAT_MAX), STEP, ACCEL_MAX, DECEL_MAX)
    t_point = np.concatenate([[0.0], np.cumsum(STEP / v[:-1])])
    t, a_lat = g.lateral_acceleration_series(kappa, v, STEP, DT)

    if len(a_lat) >= 100:
        sos = butter(2, BAND_HZ, btype="bandpass", fs=1.0 / DT, output="sos")
        weighted = sosfiltfilt(sos, a_lat)
    else:
        weighted = np.zeros_like(a_lat)
    return SimpleNamespace(raw=raw, masked=masked, limits=limits, recorded=recorded, tagged=tagged, nearest=nearest, one_lane=one_lane, unpaved=unpaved, v=v, t_point=t_point, t=t, a_lat=a_lat, weighted=weighted)
