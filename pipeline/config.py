"""対象の県の設定。環境変数 PREF で県を選ぶ（既定は gunma）。

例: PREF=iwate .venv/bin/python pipeline/01_extract.py
途中の結果は data/work/<県>/、できあがりは data/out/<県>/ に置く。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# name: OpenStreetMap の行政界の名前、source: Geofabrik の地方のデータ、epsg: 平面直角座標系、
# road: 都道府県道の呼び方（省略すると「県道」）
# 平面直角座標系（JGD2011）は、都道府県ごとに決まっている系を使う。EPSG の番号は 6668 + 系の番号。
# 離島で別の系が決まっている都道県（北海道、東京都、鹿児島県、沖縄県）は、1つの系にまとめて計算する。
# 北海道は第 XI〜XIII 系に分かれるので、中央の第 XII 系を使う。東西の端では長さが 0.1〜0.2% ほど伸びるが、
# 曲率や指数への影響は小さい。東京都は第 IX 系、鹿児島県は第 II 系、沖縄県は第 XV 系を使う。
PREFECTURES = {
    "hokkaido": {"name": "北海道", "source": "hokkaido-latest.osm.pbf", "epsg": 6680, "road": "道道"},  # 第 XII 系
    "aomori": {"name": "青森県", "source": "tohoku-latest.osm.pbf", "epsg": 6678},  # 第 X 系
    "iwate": {"name": "岩手県", "source": "tohoku-latest.osm.pbf", "epsg": 6678},  # 第 X 系
    "miyagi": {"name": "宮城県", "source": "tohoku-latest.osm.pbf", "epsg": 6678},  # 第 X 系
    "akita": {"name": "秋田県", "source": "tohoku-latest.osm.pbf", "epsg": 6678},  # 第 X 系
    "yamagata": {"name": "山形県", "source": "tohoku-latest.osm.pbf", "epsg": 6678},  # 第 X 系
    "fukushima": {"name": "福島県", "source": "tohoku-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "ibaraki": {"name": "茨城県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "tochigi": {"name": "栃木県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "gunma": {"name": "群馬県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "saitama": {"name": "埼玉県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "chiba": {"name": "千葉県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "tokyo": {"name": "東京都", "source": "kanto-latest.osm.pbf", "epsg": 6677, "road": "都道"},  # 第 IX 系
    "kanagawa": {"name": "神奈川県", "source": "kanto-latest.osm.pbf", "epsg": 6677},  # 第 IX 系
    "niigata": {"name": "新潟県", "source": "chubu-latest.osm.pbf", "epsg": 6676},  # 第 VIII 系
    "toyama": {"name": "富山県", "source": "chubu-latest.osm.pbf", "epsg": 6675},  # 第 VII 系
    "ishikawa": {"name": "石川県", "source": "chubu-latest.osm.pbf", "epsg": 6675},  # 第 VII 系
    "fukui": {"name": "福井県", "source": "chubu-latest.osm.pbf", "epsg": 6674},  # 第 VI 系
    "yamanashi": {"name": "山梨県", "source": "chubu-latest.osm.pbf", "epsg": 6676},  # 第 VIII 系
    "nagano": {"name": "長野県", "source": "chubu-latest.osm.pbf", "epsg": 6676},  # 第 VIII 系
    "gifu": {"name": "岐阜県", "source": "chubu-latest.osm.pbf", "epsg": 6675},  # 第 VII 系
    "shizuoka": {"name": "静岡県", "source": "chubu-latest.osm.pbf", "epsg": 6676},  # 第 VIII 系
    "aichi": {"name": "愛知県", "source": "chubu-latest.osm.pbf", "epsg": 6675},  # 第 VII 系
    "mie": {"name": "三重県", "source": "kansai-latest.osm.pbf", "epsg": 6674},  # 第 VI 系
    "shiga": {"name": "滋賀県", "source": "kansai-latest.osm.pbf", "epsg": 6674},  # 第 VI 系
    "kyoto": {"name": "京都府", "source": "kansai-latest.osm.pbf", "epsg": 6674, "road": "府道"},  # 第 VI 系
    "osaka": {"name": "大阪府", "source": "kansai-latest.osm.pbf", "epsg": 6674, "road": "府道"},  # 第 VI 系
    "hyogo": {"name": "兵庫県", "source": "kansai-latest.osm.pbf", "epsg": 6673},  # 第 V 系
    "nara": {"name": "奈良県", "source": "kansai-latest.osm.pbf", "epsg": 6674},  # 第 VI 系
    "wakayama": {"name": "和歌山県", "source": "kansai-latest.osm.pbf", "epsg": 6674},  # 第 VI 系
    "tottori": {"name": "鳥取県", "source": "chugoku-latest.osm.pbf", "epsg": 6673},  # 第 V 系
    "shimane": {"name": "島根県", "source": "chugoku-latest.osm.pbf", "epsg": 6671},  # 第 III 系
    "okayama": {"name": "岡山県", "source": "chugoku-latest.osm.pbf", "epsg": 6673},  # 第 V 系
    "hiroshima": {"name": "広島県", "source": "chugoku-latest.osm.pbf", "epsg": 6671},  # 第 III 系
    "yamaguchi": {"name": "山口県", "source": "chugoku-latest.osm.pbf", "epsg": 6671},  # 第 III 系
    "tokushima": {"name": "徳島県", "source": "shikoku-latest.osm.pbf", "epsg": 6672},  # 第 IV 系
    "kagawa": {"name": "香川県", "source": "shikoku-latest.osm.pbf", "epsg": 6672},  # 第 IV 系
    "ehime": {"name": "愛媛県", "source": "shikoku-latest.osm.pbf", "epsg": 6672},  # 第 IV 系
    "kochi": {"name": "高知県", "source": "shikoku-latest.osm.pbf", "epsg": 6672},  # 第 IV 系
    "fukuoka": {"name": "福岡県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "saga": {"name": "佐賀県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "nagasaki": {"name": "長崎県", "source": "kyushu-latest.osm.pbf", "epsg": 6669},  # 第 I 系
    "kumamoto": {"name": "熊本県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "oita": {"name": "大分県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "miyazaki": {"name": "宮崎県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "kagoshima": {"name": "鹿児島県", "source": "kyushu-latest.osm.pbf", "epsg": 6670},  # 第 II 系
    "okinawa": {"name": "沖縄県", "source": "kyushu-latest.osm.pbf", "epsg": 6683},  # 第 XV 系
}

KEY = os.environ.get("PREF", "gunma")
# UNPAVED=1 で実行すると、未舗装と記録された道も含めて計算する（画面の「未舗装の道も含める」の設定に使う）。
# 途中の結果と、できあがりのファイルの名前に VARIANT を付けて、ふだんの結果とは別に置く
UNPAVED = os.environ.get("UNPAVED") == "1"
VARIANT = "_unpaved" if UNPAVED else ""
if KEY not in PREFECTURES:
    sys.exit(f"PREF={KEY} は未登録です。使える値: {', '.join(PREFECTURES)}")

NAME = PREFECTURES[KEY]["name"]
CODE = f"{list(PREFECTURES).index(KEY) + 1:02d}"  # 都道府県コード（登録の順が、コードの順）
ROAD_LABEL = PREFECTURES[KEY].get("road", "県道")  # 国道ではない道（主要地方道、一般の都道府県道）の呼び方
EPSG = PREFECTURES[KEY]["epsg"]
SOURCE = ROOT / "data/raw" / PREFECTURES[KEY]["source"]
WORK = ROOT / "data/work" / KEY
OUT = ROOT / "data/out" / KEY
WORK.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
