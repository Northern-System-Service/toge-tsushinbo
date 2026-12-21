"""都道府県ごとの updown.json（12_updown.py）を、画面で読む 1 つのファイルにまとめる（試作）。

実行: .venv/bin/python pipeline/13_updown_all.py（12_updown.py を全都道府県で実行したあと）
出力: data/out/updown.json … {県: {順位表の接尾辞（""、"_lane"、"_unpaved"、"_lane_unpaved"）: {順位: [勾配の揺らぎ, 10 m の標高の割合, 橋・トンネルの割合]}}}
値のない区間（標高のデータが足りない）は入れない。
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data/out"


# UPDOWN_DEM=5m で計算したとき、10 m の標高（DEM10B。等高線から作った粗いデータ）の点がこの割合以上の区間は、勾配の揺らぎを使わない。
# 5 m と 10 m の所が混ざると、10 m の所が多い区間だけ値が大きく出るため（既定の 10 m だけの計算では、この除外は使わない）
MAX_SHARE10 = 0.1


def main():
    table, count, missing, coarse = {}, 0, 0, 0
    for path in sorted(OUT.glob("*/updown.json")):
        key = path.parent.name
        data = json.loads(path.read_text(encoding="utf-8"))
        table[key] = {}
        for variant, items in data.items():
            table[key][variant] = {}
            for rank, item in items.items():
                if "g" not in item:
                    missing += 1
                    continue
                if item.get("dem") != "10m" and item["share10"] >= MAX_SHARE10:  # 10 m の標高の所が多い区間は、値を出さない（理由がわかるよう、割合は残す。10 m だけで計算したときは外さない）
                    table[key][variant][rank] = [None, item["share10"], item["struct"]]
                    coarse += 1
                    continue
                table[key][variant][rank] = [item["g"], item["share10"], item["struct"]]
                count += 1
    target = OUT / "updown.json"
    target.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出しました: {target}（{len(table)} 都道府県、値あり {count} 区間、値なし {missing} 区間、10 m の標高が多くて外した {coarse} 区間、{target.stat().st_size / 1e3:.0f} kB）")


if __name__ == "__main__":
    main()
