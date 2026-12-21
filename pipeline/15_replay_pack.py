"""「再現」の値（14_replay.py）を、県ごとに 1 つの小さなファイルにまとめる。

実行: PREF=gunma .venv/bin/python pipeline/15_replay_pack.py
出力: data/out/replay/<県>.bin   区間ごとに gzip で縮めた値を、並べてつないだもの
      data/out/replay/<県>.json  { 見出し: { 県の中の順位: [始まりの位置, 長さ] } }（単位はバイト）
画面は .json で位置を調べ、.bin から、その区間の分だけを読む（web/src/replay.js）。

区間の値は [経度, 緯度, 速さ, 横加速度, 橋・トンネルの範囲]。はじめの 4 つは、整数（経度・緯度は 10 万倍、速さは 10 倍、
横加速度は 100 倍）にして、隣の点との差で書く（値が小さくなり、よく縮む）。もとの値の桁は落とさない。
"""

import gzip
import json

from config import KEY, OUT, ROOT, WORK

SOURCE = WORK / "replay"
DEST = ROOT / "data/out/replay"
TABLES = {"base": "segments", "_lane": "segments_lane", "_unpaved": "segments_unpaved", "_lane_unpaved": "segments_lane_unpaved", "difficulty": "segments_difficulty"}


def deltas(values, scale):
    ints = [round(v * scale) for v in values]
    return [b - a for a, b in zip([0] + ints, ints)]


def pack(item):
    data = [deltas(item["lon"], 1e5), deltas(item["lat"], 1e5), deltas(item["v"], 10), deltas(item["a"], 100), item["s"]]
    return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), 9, mtime=0)


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    body, index, missing = bytearray(), {}, 0
    for key, table in TABLES.items():
        path = OUT / f"{table}.geojson"
        if not path.exists():
            continue
        # いまの順位表にある区間だけを入れる（前の計算の残りは入れない）
        for feature in json.loads(path.read_text(encoding="utf-8"))["features"]:
            rank = feature["properties"]["rank"]
            source = SOURCE / f"{key}_{rank}.json"
            if not source.exists():
                missing += 1
                continue
            data = pack(json.loads(source.read_text(encoding="utf-8")))
            index.setdefault(key, {})[rank] = [len(body), len(data)]
            body += data
    (DEST / f"{KEY}.bin").write_bytes(body)
    (DEST / f"{KEY}.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    print(f"{KEY}: {sum(map(len, index.values()))} 区間、{len(body) / 1e6:.2f} MB" + (f"（値のない区間 {missing}）" if missing else ""))


if __name__ == "__main__":
    main()
