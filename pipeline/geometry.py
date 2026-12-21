"""点の打ち直し、曲率、速度、横加速度、指数の共通の関数。

座標はメートル単位の平面座標（平面直角座標系など）を前提にする。
"""

import re

import numpy as np
import shapely
from scipy.signal import butter, savgol_filter, sosfiltfilt

DEFAULT_SPEED_KMH = 60.0  # 制限速度の記録がない道の上限の速度（中央線のある一般道路の法定速度）

# 車が通れないとみなすタグの値
UNPAVED_SURFACES = ("unpaved", "gravel", "fine_gravel", "compacted", "dirt", "ground", "earth", "mud", "sand", "grass", "pebblestone", "rock")
NO_ACCESS_VALUES = ("no", "private")  # 通行不可、関係者のみ


TOLL_ROAD = "有料道路"  # 国道でも県道でもない有料道路の種別。路線番号の代わりに、道の名前で呼ぶ


def route_label(road_class, ref):
    """路線の呼び方。「国道18号」「県道56号」。有料道路は、道の名前そのもの。
    番号が分からない道（OpenStreetMap の ref が「(番号なし)」など）は、「県道」とだけ呼ぶ（道の名前を後ろに添える）。"""
    if road_class == TOLL_ROAD:
        return str(ref)
    return f"{road_class}{ref}号" if re.search(r"\d", str(ref)) else road_class


def clean_name(name):
    """OpenStreetMap の名前を、画面に出す形に整える。
    「;」で区切って並べた名前は最初の 1 つだけを使い、かっこで添えた英語の名前（「(Shirogane Pass)」など）は外す。"""
    if not isinstance(name, str):
        return name
    name = name.split(";")[0].strip()
    return re.sub(r"\s*[(（][^()（）]*[A-Za-z][^()（）]*[)）]", "", name).strip()


def positive_number(value):
    """正の有限な数値だけを読み取り、その他のタグ値は無視する。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) and number > 0 else None


def speed_limit(maxspeed):
    """元の線のタグから、速度上限 [km/h] と適用した規則を返す。

    制限速度の記録があればその値、なければ DEFAULT_SPEED_KMH とする。
    車線の数などからの推定はしない。
    """
    tagged = positive_number(maxspeed)
    if tagged is not None:
        return tagged, "tagged"
    return DEFAULT_SPEED_KMH, "default"


def not_drivable_reason(surface, access, motor_vehicle, vehicle):
    """車が通れない道なら理由（"unpaved" か "no_access"）を、通れる道なら None を返す。

    未舗装の路面、または通行不可・関係者のみの記録がある道を、通れないとみなす。
    記録のない道は通れるものとして扱う。許可制（permit）の道は除かない（is_permit で印を付ける）。
    一般の車は入れなくても、バスの乗客が通る道があるため（尾瀬の鳩待峠など）。

    通行の記録は、対象の狭いものを優先する（自動車 > 車両 > 全体）。
    「車両は不可、自動車は可」という自動車専用の道は、通れる道になる。
    """
    for value in (motor_vehicle, vehicle, access):
        if isinstance(value, str):
            if value in NO_ACCESS_VALUES:
                return "no_access"
            break
    if surface in UNPAVED_SURFACES:
        return "unpaved"
    return None


def is_permit(access, motor_vehicle, vehicle):
    """許可制の道かどうか。通行の記録は、not_drivable_reason と同じく、対象の狭いものを優先する。"""
    for value in (motor_vehicle, vehicle, access):
        if isinstance(value, str):
            return value == "permit"
    return False


def drop_not_drivable(roads, keep_unpaved=False):
    """車が通れない道を除いた道路と、除いた道路を返す。

    keep_unpaved=True なら、未舗装の道は除かない（通行不可・関係者のみの道は、どちらでも除く）。
    残した道路には、未舗装かどうかの列（unpaved）を付ける。
    """
    reasons = [
        not_drivable_reason(r.surface, r.access, r.motor_vehicle, r.vehicle) for r in roads.itertuples()
    ]
    roads = roads.assign(not_drivable=reasons)
    roads["unpaved"] = roads["not_drivable"] == "unpaved"
    excluded = roads["not_drivable"].notna() & ~(roads["unpaved"] & keep_unpaved)
    return roads[~excluded], roads[excluded]


def junction_points(lines):
    """同じ頂点につながる線分が3本以上ある交差点を返す。"""
    segments = []
    for line in lines:
        xy = shapely.get_coordinates(line)
        # 線分の両端を数えることで、途中の頂点は2、端点は1になる。
        segments.extend((xy[:-1], xy[1:]))
    if not segments:
        return shapely.points(np.empty((0, 2)))
    xy, degree = np.unique(np.concatenate(segments), axis=0, return_counts=True)
    return shapely.points(xy[degree >= 3])


def junction_mask(xy, tree, radius):
    """交差点の半径 radius [m] 以内にある点を空間索引で探す。"""
    mask = np.zeros(len(xy), dtype=bool)
    point_ids, _ = tree.query(shapely.points(xy), predicate="dwithin", distance=radius)
    mask[point_ids] = True
    return mask


def resample(line, step=10.0):
    """線に沿って step [m] ごとに点を打ち直す。"""
    distances = np.arange(0.0, line.length, step)
    points = shapely.line_interpolate_point(line, distances)
    return shapely.get_coordinates(points)


def smooth(xy, window=7, order=2):
    """座標をなめらかにする。点が少なければそのまま返す。"""
    if len(xy) < window:
        return xy
    return savgol_filter(xy, window, order, axis=0)


def signed_curvature(xy):
    """連続する3点を通る円から曲率 [1/m] を求める。左カーブが正。"""
    p0, p1, p2 = xy[:-2], xy[1:-1], xy[2:]
    a, b, c = p1 - p0, p2 - p1, p2 - p0
    cross = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    denom = (
        np.linalg.norm(a, axis=1)
        * np.linalg.norm(b, axis=1)
        * np.linalg.norm(c, axis=1)
    )
    kappa = np.zeros(len(xy))
    np.divide(2.0 * cross, denom, out=kappa[1:-1], where=denom > 0)
    return kappa


def speed_profile(kappa, v_limit_kmh=60.0, a_lat_max=3.0):
    """点ごとの速度 [m/s]。上限の速度と、カーブで出せる速度の小さいほう。"""
    v_limit = v_limit_kmh / 3.6
    with np.errstate(divide="ignore"):
        v_curve = np.sqrt(a_lat_max / np.abs(kappa))
    return np.minimum(v_limit, v_curve)


def limit_longitudinal(v, step, accel_max, decel_max):
    """速度の変化を、加速 accel_max、減速 decel_max [m/s²] までに抑えた速度 [m/s] を返す。

    v は、地点ごとに独立に決めた速度（上限）。そのままでは、カーブの手前で一瞬で減速し、
    出口で一瞬で加速することになる。ここでは、もとの速度を超えない範囲で、
    1. 終わりから始まりへたどり、先のカーブまでに decel_max で減速しきれる速度に抑える
    2. 始まりから終わりへたどり、手前の地点から accel_max で届く速度に抑える
    点の間隔 step [m] の間は、一定の加速度で走るとする（v2² = v1² + 2 a step）。
    """
    v = np.asarray(v, dtype=float).copy()
    for i in range(len(v) - 2, -1, -1):
        v[i] = min(v[i], np.sqrt(v[i + 1] ** 2 + 2.0 * decel_max * step))
    for i in range(1, len(v)):
        v[i] = min(v[i], np.sqrt(v[i - 1] ** 2 + 2.0 * accel_max * step))
    return v


def lateral_acceleration_series(kappa, v, step=10.0, dt=0.1):
    """横加速度 [m/s²] を、一定の時間刻み dt [s] に並べ直す。"""
    a_lat = v**2 * kappa
    t = np.concatenate([[0.0], np.cumsum(step / v[:-1])])
    t_uniform = np.arange(0.0, t[-1], dt)
    return t_uniform, np.interp(t_uniform, t, a_lat)


def simple_index(a_lat, length_km, threshold=0.5):
    """簡易版の指数。1 km あたりの切り返しの回数 × 横加速度の大きさ。"""
    strong = a_lat[np.abs(a_lat) > threshold]
    if len(strong) < 2 or length_km <= 0:
        return 0.0
    reversals = np.count_nonzero(np.diff(np.sign(strong)) != 0)
    rms = np.sqrt(np.mean(a_lat**2))
    return float(reversals / length_km * rms)


def dose_index(a_lat, dt=0.1, band=(0.1, 0.5)):
    """band の範囲の成分の (合計にあたる値, 時間あたりの強さ)。"""
    if len(a_lat) < 100:
        return 0.0, 0.0
    sos = butter(2, band, btype="bandpass", fs=1.0 / dt, output="sos")
    weighted = sosfiltfilt(sos, a_lat)
    dose = np.sqrt(np.sum(weighted**2) * dt)
    rms = np.sqrt(np.mean(weighted**2))
    return float(dose), float(rms)
