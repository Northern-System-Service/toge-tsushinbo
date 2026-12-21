# データのライセンスと出典

このフォルダのデータは、OpenStreetMap のデータから計算した物です。データベースとして [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/) で公開します。リポジトリの LICENSE（MIT）は、プログラムだけに当てはまり、このデータには当てはまりません。データを使うときは、ODbL の条件に加えて、下の出典も表示してください。`width.json` の `license` は、もとの国土数値情報のライセンスで、このデータ全体のライセンスではありません。

- 道路：[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)（ODbL 1.0。配布元 Geofabrik、2026 年 11 月 26〜30 日のデータ）
- 道の幅（`width*.json` と、各ファイルの幅の項目）：[「国土数値情報（道路データ）」（国土交通省）](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N13-2024.html)（CC BY 4.0）を加工して作成
- アップダウン（`updown.json`、`national*_ud*.geojson`）：[地理院タイル（標高タイル（基盤地図情報数値標高モデル））](https://maps.gsi.go.jp/development/ichiran.html)を加工して作成。区間ごとの集計値だけで、標高の値は入っていません
- 県境（`pref_borders.geojson`）：OpenStreetMap の行政界を、[Natural Earth](https://www.naturalearthdata.com/)（パブリックドメイン）の陸地で切り取って作成

道路の形と、仮定した速度から計算した目安です。国土交通省や国土地理院が作成した物ではありません。データの正しさは保証しません。

## ファイル

`<県>/` は都道府県ごと、`national` で始まる物は全国の上位 100 です。

| ファイル | 内容 |
|---|---|
| `<県>/segments.geojson` | 酔いやすさの順位表。名前の `_lane` は「狭い道は遅めに走る」、`_unpaved` は「未舗装の道も含める」の計算 |
| `<県>/segments_difficulty.geojson` | 走りにくさの順位表 |
| `<県>/roads.pmtiles` | 500 m ごとの線（レイヤー名 `roads`）。`roads_unpaved` は未舗装の道がある路線、`roads_difficulty` は走りにくさ |
| `<県>/width.json`、`difficulty.json` | 道の幅の区分、走りにくさのまとめ |
| `national_msdv*.geojson` | 全国の順位表（酔いの量の順）。`national.geojson`、`national_lane*.geojson` は、いちばん揺れる 5 分間の順 |
| `national_roads*.pmtiles` | 全国の表示で使う、全国の順位表に載る区間に沿った 500 m ごとの線 |
| `prefectures.json`、`pref_borders.geojson` | 計算した都道府県の一覧と範囲、地図に描く県境の線 |
| `national*_ud*.geojson`、`updown.json` | アップダウンの順位表と、区間ごとの値 |
| `replay/<県>.bin`、`<県>.json` | 再現で使う、区間ごとの 10 m おきの点、速度、左右の揺れ（`.json` は、`.bin` の中の区間の位置） |

## 主な項目

| 項目 | 内容 |
|---|---|
| `rank` | 順位（県の順位表は、`peak` の大きい順） |
| `peak`、`mean` | いちばん揺れる 5 分間と、区間全体の揺れの強さ（m/s²）。走りにくさの順位表では、点数 |
| `msdv` | 酔いの量（`mean` × √(`minutes` × 60)）。全国の順位表にだけある項目で、県の順位表では、画面がこの式で計算する |
| `length_km`、`minutes`、`speed_kmh` | 長さ、仮定した速度での所要時間（分）、平均の速度 |
| `maxspeed_share` | 制限速度の記録がある長さの割合 |
| `one_lane_share` | 1 車線とみなした長さの割合 |
| `dose`、`speed` | 500 m ごとの線の、揺れの強さと仮定した速度。`_lane` が付く物は「狭い道は遅めに走る」の値 |
| `grade` | 走りにくさのランク（1：走りやすい 〜 4：走りにくい） |
| `w` | 道の幅（1：3 m 未満、2：3〜5.5 m、3：5.5〜13 m、4：13 m 以上、0：不明） |
