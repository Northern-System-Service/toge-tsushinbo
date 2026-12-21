"""人工のデータで geometry.py を確かめる。

実行: .venv/bin/python pipeline/test_geometry.py
"""

import numpy as np
import shapely

import geometry as g


def circle(radius, clockwise=False, n=720):
    theta = np.linspace(0.0, 2.0 * np.pi, n)
    if clockwise:
        theta = -theta
    return shapely.LineString(np.column_stack([radius * np.cos(theta), radius * np.sin(theta)]))


def winding_road(length=5000.0, half_period=200.0, amplitude=30.0):
    x = np.arange(0.0, length + 1.0, 1.0)
    y = amplitude * np.sin(np.pi * x / half_period)
    return shapely.LineString(np.column_stack([x, y]))


def index_of(line):
    xy = g.smooth(g.resample(line))
    kappa = g.signed_curvature(xy)
    v = g.speed_profile(kappa)
    _, a_lat = g.lateral_acceleration_series(kappa, v)
    return g.simple_index(a_lat, line.length / 1000.0), g.dose_index(a_lat)[1]


def main():
    # 横棒の途中の頂点が2、縦棒の端点が1で、中央だけ次数3になる。
    junctions = g.junction_points([
        shapely.LineString([(-100, 0), (0, 0), (100, 0)]),
        shapely.LineString([(0, 0), (0, 100)]),
    ])
    assert len(junctions) == 1
    assert np.array_equal(shapely.get_coordinates(junctions), [[0, 0]])
    # 単なる線の継ぎ目（次数2）は交差点に数えない。
    assert len(g.junction_points([
        shapely.LineString([(-100, 0), (0, 0)]),
        shapely.LineString([(0, 0), (100, 0)]),
    ])) == 0
    assert len(g.junction_points([])) == 0
    print("T字路の交差点: 中央の1点（途中の頂点2 + 端点1）")

    xy = np.array([[0, 0], [30, 0], [30.001, 0], [0, -20], [100, 100]])
    mask = g.junction_mask(xy, shapely.STRtree(junctions), 30.0)
    assert np.array_equal(mask, [True, True, False, True, False])
    assert not g.junction_mask(xy, shapely.STRtree([]), 30.0).any()
    print("交差点マスク: 30 m の境界を含み、範囲外と交差点なしを区別")

    assert g.speed_limit(" 40 ") == (40.0, "tagged")
    assert g.speed_limit("40.5") == (40.5, "tagged")
    for invalid in (None, "", "signals", "40;60", "40 mph", "0", "-10", "nan", "inf"):
        assert g.speed_limit(invalid) == (60.0, "default")
    assert np.allclose(g.speed_profile(np.zeros(3), np.array([30., 40., 60.])) * 3.6, [30, 40, 60])
    print("速度上限: 有効なタグ優先、記録がなければ 60 km/h、配列指定を確認")

    assert g.not_drivable_reason(None, None, None, None) is None
    assert g.not_drivable_reason("asphalt", "yes", None, None) is None
    assert g.not_drivable_reason("unpaved", None, None, None) == "unpaved"
    assert g.not_drivable_reason("asphalt", None, "no", None) == "no_access"
    assert g.not_drivable_reason(None, "private", None, None) == "no_access"
    assert g.not_drivable_reason(None, None, None, "no") == "no_access"
    assert g.not_drivable_reason(None, "permit", "permit", None) is None  # 許可制は除かず、印を付ける
    assert g.is_permit("permit", "permit", None) and g.is_permit("permissive", "permit", None)
    assert not g.is_permit("permit", "yes", None) and not g.is_permit(None, None, None)
    assert g.not_drivable_reason(None, None, "permissive", None) is None  # 黙認は除かない
    # 対象の狭い記録を優先する（自動車 > 車両 > 全体）
    assert g.not_drivable_reason("asphalt", None, "yes", "no") is None  # 自動車専用の道
    assert g.not_drivable_reason(None, "no", "yes", None) is None
    assert g.not_drivable_reason(None, "yes", "no", None) == "no_access"
    assert g.not_drivable_reason(None, "yes", None, "private") == "no_access"
    assert g.not_drivable_reason(None, float("nan"), float("nan"), "no") == "no_access"  # 欠損は記録なし

    # 未舗装を含める計算では、未舗装の道だけを残す。通行不可の道は、未舗装でも除く
    import pandas as pd
    frame = pd.DataFrame({
        "surface": ["asphalt", "gravel", "gravel", None],
        "access": [None, None, "no", "private"],
        "motor_vehicle": [None] * 4,
        "vehicle": [None] * 4,
    })
    kept, dropped = g.drop_not_drivable(frame)
    assert list(kept.index) == [0] and not kept["unpaved"].any()
    kept, dropped = g.drop_not_drivable(frame, keep_unpaved=True)
    assert list(kept.index) == [0, 1] and list(kept["unpaved"]) == [False, True] and list(dropped.index) == [2, 3]
    print("通れない道: 未舗装と通行不可を除き、記録なし・許可制・黙認は残す")

    left = g.signed_curvature(g.resample(circle(100.0)))
    right = g.signed_curvature(g.resample(circle(100.0, clockwise=True)))
    assert np.allclose(left[1:-1], 0.01, atol=1e-4), left[1:-1].mean()
    assert np.allclose(right[1:-1], -0.01, atol=1e-4), right[1:-1].mean()
    print(f"円（半径 100 m）の曲率: 左 {left[1:-1].mean():.4f} / 右 {right[1:-1].mean():.4f}")

    straight = shapely.LineString([(0, 0), (5000, 0)])
    assert np.allclose(g.signed_curvature(g.resample(straight)), 0.0)
    print("直線の曲率: 0")

    v = g.speed_profile(np.array([1.0 / 30.0]))[0] * 3.6
    assert abs(v - 34.2) < 0.1, v
    print(f"半径 30 m のカーブでの速度: {v:.1f} km/h")

    # 加速と減速の制限: 60 km/h の直線の途中に、20 km/h まで落とすカーブが1つある場合
    limit = np.full(101, 60.0 / 3.6)
    limit[50] = 20.0 / 3.6
    smooth_v = g.limit_longitudinal(limit, 10.0, accel_max=1.0, decel_max=2.0)
    assert np.all(smooth_v <= limit + 1e-12) and smooth_v[50] == limit[50]
    accel = np.diff(smooth_v**2) / (2.0 * 10.0)  # 点の間の加速度 [m/s²]
    assert accel.max() <= 1.0 + 1e-9 and accel.min() >= -2.0 - 1e-9, (accel.min(), accel.max())
    # 減速は 2 m/s² なので約 62 m、加速は 1 m/s² なので約 123 m かかる
    assert smooth_v[43] == limit[43] and smooth_v[44] < limit[44] and smooth_v[62] < limit[62] and smooth_v[63] == limit[63]
    assert np.allclose(g.limit_longitudinal(np.full(20, 10.0), 10.0, 1.0, 2.0), 10.0)
    print(f"加速と減速の制限: 減速 {(50 - 44 + 1) * 10} m、加速 {(62 - 50) * 10} m をかけて、20 km/h のカーブを通る")

    simple, rms = index_of(winding_road())
    assert simple > 0 and rms > 0
    print(f"切り返しの続く 5 km の道: 簡易版 {simple:.1f} / 本格版 {rms:.3f}")

    simple0, rms0 = index_of(straight)
    assert simple0 == 0.0 and abs(rms0) < 1e-9
    print("5 km の直線: 簡易版 0 / 本格版 0")

    print("すべて通りました")


if __name__ == "__main__":
    main()
