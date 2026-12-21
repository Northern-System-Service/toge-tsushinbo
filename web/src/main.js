import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// 地図の部品（MapLibre）の作業用ファイル（ワーカー）。組み立てるとき（vite build）に一緒に出力し、その場所を教える
// （教えないと、組み立てたものではワーカーを読めず、地図に何も出ない。開発用のサーバーでは教えなくても動いていた）
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";
import { cardSpace, isPhone, keepDetailInside, setupLayout } from "./layout.js";
import "./style.css";
maplibregl.setWorkerUrl(maplibreWorkerUrl);

// 淡色地図のズーム 8 以下（日本とその周辺・全球）は、地理院タイルの出典に加えて、この出典も示す決まり（地理院タイル一覧の備考）
const VMAP0 = 'Shoreline data is derived from: United States. National Imagery and Mapping Agency. "Vector Map Level 0 (VMAP0)." Bethesda, MD: Denver, CO: The Agency; USGS Information Services, 1997.';

// 500 m の区切りの線は、ベクトルタイル（PMTiles。1 つのファイルから、見ている範囲の分だけを読む）で渡す
maplibregl.addProtocol("pmtiles", new Protocol().tile);
const tilesUrl = (path) => `pmtiles://${new URL(path, location.href).href}`;
const ROADS_LAYER = "roads"; // タイルの中のレイヤーの名前（pipeline/07_tiles.py の LAYER と同じ）

// ---- 設定 -------------------------------------------------------------

// 色分けと順位に使う値：4〜30 秒の周期で左右に振られる強さ（m/s²）。
// 速度は、制限速度の記録があればその速度、なければ 60 km/h を上限に走ると仮定している。
// 色の区切り（STOPS）は、群馬県の計算結果の分布（中央値、90%、99% 付近）から決めた仮の値
const STOPS = [0, 0.8, 1.5, 1.9];

// 速度の仮定。tag はこれまでの計算、lane は1車線の道の速度を下げた計算（データがある県だけで選べる）
const MODES = {
  tag: {
    label: "制限速度の記録",
    file: "segments.geojson",
    suffix: "",
    property: "dose",
    speed: "speed",
    otherRank: "rank_lane",
  },
  lane: {
    label: "車線の数で調整",
    file: "segments_lane.geojson",
    suffix: "_lane",
    property: "dose_lane",
    speed: "speed_lane",
    otherRank: "rank_dose",
  },
};

// 走りにくさ（道の造りから見た、運転の大変さ）のモード。計算した都道府県だけにある。
// 国土交通省「道路の走りやすさマップ」の判定の手順をもとに、500 m ごとにランク A〜D（grade 1〜4）を付けたもの。
// 速度の仮定は使わない。順位は、独自の「走りにくさの点」（points、区間では peak）で付けている
const DIFFICULTY = {
  label: "走りにくさ",
  file: "segments_difficulty.geojson",
  suffix: "_difficulty",
  property: "points",
  speed: null,
  otherRank: null,
};
// ランクの記号と、ふだんの言い方（difficulty.json の labels がなければ、これを使う）
const GRADES = ["A", "B", "C", "D"];
const GRADE_LABELS = { A: "走りやすい", B: "やや走りやすい", C: "やや走りにくい", D: "走りにくい" };
const VIEWS = { curve: "カーブ", difficulty: "走りにくさ" }; // URL の view の値 → 切り替えのボタンの文言
const NATIONAL = "all"; // 全国の順位表を表すキー
const COLORS = ["#c9ccd1", "#f2c94c", "#f2994a", "#c0262d"];
const EMPTY = { type: "FeatureCollection", features: [] };
const TOP_N = 20; // これより下の順位の番号は、地図を拡大したときだけ出す
const MINOR_BADGE_ZOOM = 10;

// ---- 状態（県は URL に残す） ----------------------------------------------

const params = new URLSearchParams(location.search);
// 「in」は toString などの受け継いだ名前も通してしまうので、自分の持つキーだけを見る
const pick = (options, value, fallback) => (Object.hasOwn(options, value ?? "") ? value : fallback);
// 都道府県の一覧（prefectures.json。計算が済んだ都道府県だけが、北から順に入る）は、start() で読み込む
let catalog = null;
let prefByKey = {}; // キー → 都道府県（name、bounds など）
let prefKey = null; // 選んでいる都道府県のキー。全国の順位表なら NATIONAL
let pref = null; // 選んでいる都道府県（全国なら null）
const isNational = () => prefKey === NATIONAL;
const dataUrl = (file) => `./data/${prefKey}/${file}`;
// 順位表の区間のファイル。全国なら national.geojson / national_lane.geojson（走りにくさは national_difficulty.geojson）
// 未舗装の道も含める計算なら、名前に _unpaved を付けたファイル（segments_unpaved.geojson、national_lane_unpaved.geojson など）
const variant = () => (useUnpaved() ? "_unpaved" : "");
// 「長く続く揺れも数える」（酔いの量）を選んでいれば、全国は national_msdv*.geojson（酔いの量の上位 100）。都道府県は、読み込んだあとに並べ替える
// アップダウンを順位に掛けるときも、全国は、掛けた後の値の上位 100 のファイルを読む
const nationalKind = () => (useUdOrder() ? "_ud" : useLong() ? (useUpdown() ? "_msdv_ud" : "_msdv") : useUpdown() ? "_peak_ud" : "");
const segmentsUrl = (mode = currentMode()) =>
  isNational() ? `./data/national${nationalKind()}${mode.suffix}${variant()}.geojson` : dataUrl(mode.file.replace(".geojson", `${variant()}.geojson`));
// unpaved は、URL で「未舗装の道も含める」が選ばれているか（計算のない県でも、県を切り替えたときのために URL には残す）
// view は、カーブ（curve）、走りにくさ（difficulty）のどれか。そのモードのない県でも、県を切り替えたときのために URL には残す
const state = {
  mode: pick(MODES, params.get("speed"), "lane"), // 標準は「狭い道は遅めに走る」。外したときは speed=tag
  unpaved: params.get("unpaved") === "1",
  // アップダウン（試作）。"1": 順位の値 ×（1 ＋ 勾配の揺らぎ ÷ 5%）で並べる、"order": 勾配の揺らぎの大きい順に並べる、"": 数えない
  updown: ["1", "order"].includes(params.get("updown")) ? params.get("updown") : "",
  long: params.get("long") !== "0", // 長く続く揺れも数える（酔いの量の順に並べる）。標準。URL の long=0 で、いちばん揺れる 5 分の順
  view: pick(VIEWS, params.get("view"), "curve"),
};
// この県に、走りにくさの計算があるか。全国の表示では、全国の上位 100（national_difficulty.geojson）があるか
const difficultyAvailable = () => (isNational() ? catalog?.national_difficulty === true : pref?.difficulty != null);
// 長く続く揺れも数える（酔いの量の順）か。カーブのときだけ
const useLong = () => state.long && !useDifficulty();
// アップダウンも数えるか。カーブのときだけ
const useUpdown = () => state.updown === "1" && !useDifficulty();
// アップダウンの順（勾配の揺らぎの大きい順）に並べるか。カーブのときだけ
const useUdOrder = () => state.updown === "order" && !useDifficulty();
// アップダウンの強め方: 順位の値 ×（1 ＋ 勾配の揺らぎ ÷ UPDOWN_FULL）。勾配の揺らぎ 5% で 2 倍（決めの値）
const UPDOWN_FULL = 5;
// 区間の順位の値（酔いの量、または いちばん揺れる 5 分）と、アップダウンで強めた値
const baseScore = (p) => (useLong() ? p.msdv : p.peak);
const rankScore = (p) => (useUdOrder() ? p.ud_g ?? -1 : useUpdown() && p.ud_factor ? baseScore(p) * p.ud_factor : baseScore(p));
// 走りにくさのモードを表示しているか（選ばれていて、計算がある）
const useDifficulty = () => state.view === "difficulty" && difficultyAvailable();
// いま表示しているモード（URL の view の値。選ばれていても計算がなければ、カーブ）
const currentView = () => (useDifficulty() ? "difficulty" : "curve");
// 走りにくさのモードでは、速度の仮定や未舗装の設定は使わない（URL の値は、カーブに戻したときのために残す）
const currentMode = () => (useDifficulty() ? DIFFICULTY : MODES[state.mode]);
// この県（全国）に、未舗装の道も含める計算があるか
const unpavedAvailable = () => (isNational() ? catalog?.national_unpaved === true : pref?.unpaved === true);
// 未舗装の道も含める計算を表示しているか（選ばれていて、計算があり、走りにくさのモードでない）
const useUnpaved = () => state.unpaved && unpavedAvailable() && !useDifficulty();
// URL の問い合わせ（県、モード、速度の仮定、未舗装の道も含めるか、選んだ区間の順位）
// seg（順位）は、県・モード・速度の仮定・未舗装の道も含めるかで変わるので、それらと一緒のときだけ意味がある
function queryOf(key, mode = state.mode, unpaved = state.unpaved, seg = null, view = state.view, long = state.long, updown = state.updown) {
  const query = { pref: key };
  if (view !== "curve" && Object.hasOwn(VIEWS, view ?? "")) query.view = view; // カーブのときは付けない
  if (mode !== "lane") query.speed = mode; // 「狭い道は遅めに走る」が標準なので、外したときだけ付ける
  if (unpaved) query.unpaved = "1";
  if (!long) query.long = "0"; // 酔いの量の順が標準なので、外したときだけ付ける
  if (updown) query.updown = updown === true ? "1" : updown;
  if (seg != null) query.seg = String(seg);
  return new URLSearchParams(query);
}
// ページを開いたときに URL で選ばれていた区間の順位。最初の順位表を読み込んだら、その区間を選んで消す
let pendingSeg = /^\d+$/.test(params.get("seg") ?? "") ? Number(params.get("seg")) : null;
// いまの表示（と、選んでいる区間）を URL に残す
function updateUrl() {
  history.replaceState(history.state, "", `?${queryOf(prefKey, state.mode, state.unpaved, selected?.properties.rank ?? pendingSeg)}`);
}
let hasLane = false; // この県に、車線の数で調整した結果があるか
let difficultyInfo = null; // 走りにくさの計算のまとめ（difficulty.json。ランクごとの長さの割合など）。走りにくさのある県だけで読む
let loadToken = 0;

let features = []; // 順位表の区間
let byRank = new Map();
let badges = new Map(); // 順位 → 地図上の番号
let selected = null; // 選んでいる区間
let pin = null; // クリックした地点の印
let width = null; // 道の幅の区分（国土数値情報から作った別のファイル。ない県もある）。未舗装の道も含めるときは、区間の幅は width_unpaved.json のもの

const $ = (id) => document.getElementById(id);
const escapeHtml = (text) => String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// ---- 地図 -------------------------------------------------------------

// 線の太さ。道の幅の区分（地物の状態 w。1・2 が 5.5 m 未満、4 が 13 m 以上）で変える。幅がわからなければ普通の太さ
// 全国の表示で描く線。いまの速度の仮定での、上位の区間に沿う線
const nationalRoadsFilter = () => ["==", ["get", (state.mode === "lane" ? "top_lane" : "top") + nationalKind()], 1];
// 全国の表示で、線を絞り込むか。走りにくさの線（national_roads_difficulty.pmtiles）は、上位 100 の区間に沿う線だけが入っているので、絞り込まずに全部を描く
const filterNationalRoads = () => isNational() && !useDifficulty();

function widthExpression() {
  // 幅の区分は、線の属性（w）として、タイルに入っている
  let factor = ["match", ["coalesce", ["get", "w"], 0], 1, 0.45, 2, 0.45, 4, 1.7, 1];
  // 走りにくさのモードでは、D（走りにくい）の線を少し太くして目立たせる
  if (useDifficulty()) factor = ["*", factor, ["match", ["coalesce", ["get", "grade"], 0], 4, 1.5, 1]];
  return ["interpolate", ["linear"], ["zoom"], 8, ["*", 1.5, factor], 12, ["*", 4, factor], 15, ["*", 7, factor]];
}

function colorExpression() {
  if (useDifficulty()) {
    // ランク A〜D（grade 1〜4）で 4 段階に塗り分ける。ランクがない線は、いちばん薄い色で描く
    return ["match", ["coalesce", ["get", "grade"], 0], 2, COLORS[1], 3, COLORS[2], 4, COLORS[3], COLORS[0]];
  }
  // 値がない区切り（古いデータなど）は、制限速度の記録を使う設定の値で描く
  const expr = ["interpolate", ["linear"], ["coalesce", ["get", currentMode().property], ["get", "dose"]]];
  STOPS.forEach((stop, i) => expr.push(stop, COLORS[i]));
  return expr;
}

// 線を重ねる順（強い線を上に。走りにくさのモードでは、D を上に）
function sortKeyExpression() {
  if (useDifficulty()) return ["coalesce", ["get", "grade"], 0];
  return ["coalesce", ["get", currentMode().property], ["get", "dose"]];
}

let map = null;

// 地図の最初の範囲。都道府県なら、その道が収まる範囲。全国なら、計算が済んだ都道府県すべてを囲む範囲
function initialBounds() {
  const list = isNational() ? catalog.prefectures : [pref];
  const [west, south, east, north] = list.reduce(
    (acc, p) => [Math.min(acc[0], p.bounds[0]), Math.min(acc[1], p.bounds[1]), Math.max(acc[2], p.bounds[2]), Math.max(acc[3], p.bounds[3])],
    [Infinity, Infinity, -Infinity, -Infinity],
  );
  return [[west, south], [east, north]];
}

function createMap() {
  // 全国の表示では、500 m の区切りの線（roads）は、上位の区間に沿う部分だけを読み込む（全国分は大きすぎるため）
  const national = isNational();
  const sources = {
    base: {
      type: "raster",
      tiles: ["https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 18,
      attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html">地理院タイル</a>（' + VMAP0 + '）',
    },
    // 県境（隣の都道府県と接している線だけ。pipeline/10_borders.py）。県の範囲がわかるように、道の線の下に太く描く
    borders: { type: "geojson", data: "./data/pref_borders.geojson" },
    segments: { type: "geojson", data: EMPTY },
    selected: { type: "geojson", data: EMPTY },
    ends: { type: "geojson", data: EMPTY },
  };
  {
    sources.roads = {
      type: "vector",
      // 走りにくさのモードでは、ランクを付けた区切りの線（roads_difficulty.pmtiles。レイヤーの名前は同じ）を読む
      // 全国の走りにくさでは、上位 100 の区間に沿う線（national_roads_difficulty.pmtiles）
      url: tilesUrl(
        national
          ? useDifficulty()
            ? "./data/national_roads_difficulty.pmtiles"
            : `./data/national_roads${variant()}.pmtiles`
          : dataUrl(useDifficulty() ? "roads_difficulty.pmtiles" : "roads.pmtiles"),
      ),
      // 道の幅（線の太さ）に使う国土数値情報の出典も、地図の出典の欄に常に出す（CC BY 4.0 の条件）
      attribution:
        '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | 道の幅：<a href="https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N13-2024.html">「国土数値情報（道路データ）」（国土交通省）</a>を加工して作成' +
        (useUpdown() || useUdOrder() ? ' | アップダウン：<a href="https://maps.gsi.go.jp/development/ichiran.html">地理院タイル（標高タイル）</a>を加工して作成' : ""),
    };
  }
  // 未舗装の道も含めるとき（都道府県の表示）は、未舗装の部分がある路線の区切りを、roads の上に重ねて描く
  // （roads.geojson には、その路線の舗装された部分だけが入っている）
  const overlay = !national && useUnpaved();
  if (overlay) {
    sources.roads_unpaved = {
      type: "vector",
      url: tilesUrl(dataUrl("roads_unpaved.pmtiles")),
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    };
  }
  // 区切りの線のレイヤー。色・太さの決め方は roads と roads_unpaved で同じ
  const roadLayer = (id) => ({
    id,
    type: "line",
    source: id,
    "source-layer": ROADS_LAYER,
    // 全国の表示（カーブ）では、いまの速度の仮定での上位の区間に沿う線だけを描く
    ...(filterNationalRoads() ? { filter: nationalRoadsFilter() } : {}),
    layout: {
      "line-cap": "round",
      "line-join": "round",
      // 揺れの強い線（走りにくさのモードでは、走りにくい線）を上に描く
      "line-sort-key": useDifficulty() ? sortKeyExpression() : ["get", "dose"],
    },
    paint: {
      "line-width": widthExpression(),
      "line-color": colorExpression(),
    },
  });
  return new maplibregl.Map({
    container: "map",
    bounds: initialBounds(),
    fitBoundsOptions: { padding: 20 },
    style: {
      version: 8,
      sources,
      layers: [
        { id: "base", type: "raster", source: "base", paint: { "raster-saturation": -0.6, "raster-opacity": 0.8 } },
        {
          // 県境: 白い縁の上に、濃い灰の破線を重ねる（道の色と混ざらないよう、色は付けない）
          id: "borders-casing",
          type: "line",
          source: "borders",
          layout: { "line-join": "round" },
          paint: { "line-color": "#ffffff", "line-opacity": 0.8, "line-width": ["interpolate", ["linear"], ["zoom"], 5, 3, 9, 6, 13, 9] },
        },
        {
          id: "borders",
          type: "line",
          source: "borders",
          layout: { "line-join": "round" },
          paint: {
            "line-color": "#5b6472",
            "line-width": ["interpolate", ["linear"], ["zoom"], 5, 1.2, 9, 2.5, 13, 4],
            "line-dasharray": [3, 1.5],
          },
        },
        {
          // 順位表の区間を、道路の線の下に太い縁取りとして描く
          id: "segments",
          type: "line",
          source: "segments",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#3b1d5e",
            "line-opacity": 0.55,
            "line-width": ["interpolate", ["linear"], ["zoom"], 8, 4, 12, 9, 15, 14],
          },
        },
        {
          // 選んだ区間を、濃い縁取りで強調する
          id: "selected",
          type: "line",
          source: "selected",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#14213d",
            "line-width": ["interpolate", ["linear"], ["zoom"], 8, 8, 12, 15, 15, 22],
          },
        },
        roadLayer("roads"),
        ...(overlay ? [roadLayer("roads_unpaved")] : []),
        {
          // 区間の両端。どこからどこまでが1つの区間かを示す
          id: "ends",
          type: "circle",
          source: "ends",
          paint: {
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 2.5, 12, 5, 15, 7],
            "circle-color": "#ffffff",
            // 縮小しているときは、番号（badge）と同じく、21 位以下を隠す
            "circle-opacity": ["step", ["zoom"], ["case", ["get", "minor"], 0, 1], MINOR_BADGE_ZOOM, 1],
            "circle-stroke-opacity": ["step", ["zoom"], ["case", ["get", "minor"], 0, 1], MINOR_BADGE_ZOOM, 1],
            "circle-stroke-color": "#14213d",
            "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 8, 1, 12, 2],
          },
        },
      ],
    },
  });
}

// ---- 表示用の言葉 -------------------------------------------------------

// 路線の呼び方。有料道路は、番号の代わりに道の名前で呼ぶ。番号の分からない道（ref が「(番号なし)」など）は「県道」とだけ呼ぶ
const routeLabel = (p) => (p.road_class === "有料道路" ? String(p.ref) : /\d/.test(String(p.ref)) ? `${p.road_class}${p.ref}号` : p.road_class);
function routeName(p) {
  const route = routeLabel(p);
  if (p.road_class === "有料道路") return route;
  // 道の名前が路線番号の言い換え（「国道18号」など）なら、重ねて書かない
  const named = p.road_name && !["国道", "県道", "道道", "都道", "府道", "号"].some((word) => p.road_name.includes(word));
  return named ? `${route} ${p.road_name}` : route;
}
const titleOf = (p) => p.pass_name || routeName(p);
// 2つの路線が重なる道では、もう一方の路線も添える
function sharedRoutes(p) {
  const others = (p.routes ?? "").split("・").filter((route) => route && route !== routeLabel(p));
  return others.length ? `（${others.join("・")}と重複）` : "";
}
function whereOf(p) {
  if (p.pass_name) return `${routeName(p)}${sharedRoutes(p)}・${p.place}`;
  return (p.near_pass ? `${p.place}・${p.near_pass}の近く` : p.place) + sharedRoutes(p);
}
const scoreOf = (p) => p.peak.toFixed(2);

// ---- 走りにくさの言葉 ----------------------------------------------------

// ランク（grade 1〜4）→「D 走りにくい」のような言い方。ランクがなければ null
function gradeText(grade) {
  const letter = GRADES[Number(grade) - 1];
  if (!letter) return null;
  return `${letter} ${difficultyInfo?.labels?.[letter] ?? GRADE_LABELS[letter]}`;
}
const percent = (share) => `${Math.round((share ?? 0) * 100)}%`;
// 区間の、幅 3 m 未満の割合がこれ以上なら、「幅 3 m 未満」の印を付ける
const NARROW3_SHARE = 0.5;
const isNarrow3 = (p) => (p.narrow3_share ?? 0) >= NARROW3_SHARE;
// 走りにくさの区間の特徴を、短い 1〜2 行で
function difficultyFeatures(p) {
  const sharp = Number(p.sharp_per_km ?? 0).toFixed(1);
  return (
    `<p class="traits">1 車線が ${percent(p.one_lane_share)}・幅 5.5 m 未満が ${percent(p.narrow55_share)}（3 m 未満 ${percent(p.narrow3_share)}）` +
    `・急カーブが 1 km あたり ${sharp} か所・未舗装 ${percent(p.unpaved_share)}</p>`
  );
}
// 走りにくさのモードで、クリックした地点（500 m の区切り）の内容
function difficultyPointList(q, piece) {
  // 道の幅の言い方は、道の幅のデータ（width.json）の言い方。まだ読み込めていなければ、prefectures.json の言い方を使う
  const labels = width?.labels ?? catalog.width?.labels;
  const widthText = piece.properties?.w != null && labels ? (labels[piece.properties.w] ?? "不明") : null;
  return (
    `<dl class="point">` +
    `<dt>ランク</dt><dd>${gradeText(q.grade) ?? "不明"}</dd>` +
    (q.one_lane != null ? `<dt>車線</dt><dd>${q.one_lane >= 0.5 ? "1 車線" : "2 車線以上"}</dd>` : "") +
    (widthText ? `<dt>道の幅</dt><dd>${escapeHtml(widthText)}</dd>` : "") +
    `<dt>急カーブ（半径 30 m 未満）</dt><dd>${Number(q.sharp_n ?? 0)} か所</dd>` +
    ((q.unpaved ?? 0) > 0 ? `<dt>未舗装</dt><dd>あり</dd>` : "") +
    ((q.run_km ?? 0) > 0 ? `<dt>1 車線が続く長さ</dt><dd>${Number(q.run_km).toFixed(1)} km</dd>` : "") +
    `</dl>`
  );
}

// 制限速度の記録の有無
// 記録のある長さの割合。1% に満たないものを「0%」と書かない
const sharePercent = (share) => (share < 0.01 ? "1% 未満" : `${Math.round(share * 100)}%`);
const noRecord = (p) => p.maxspeed_kmh == null || p.maxspeed_share <= 0;
// 計算に使った、速度の上限の決め方（例：「60 km/h（制限速度の記録なし）。1 車線の所（70%）は 50 km/h、幅 3 m 未満は 40 km/h まで。」）
function recordSentence(p) {
  if (hasUnpaved(p) && p.unpaved_share >= 0.995) return `${UNPAVED_KMH} km/h（すべて未舗装）。`;
  let text;
  if (noRecord(p)) text = "60 km/h（制限速度の記録なし）。";
  else if (p.maxspeed_share >= 0.9) text = `${p.maxspeed_kmh} km/h（制限速度の記録）。`;
  else text = `制限速度の記録がある所（${sharePercent(p.maxspeed_share)}）は主に ${p.maxspeed_kmh} km/h、ない所は 60 km/h。`;
  if (currentMode() === MODES.lane && p.one_lane_share > 0) text += `1 車線の所（${sharePercent(p.one_lane_share)}）は 50 km/h、幅 3 m 未満は 40 km/h まで。`;
  if (hasUnpaved(p)) text += `未舗装の所（${sharePercent(p.unpaved_share)}）は ${UNPAVED_KMH} km/h まで。`;
  return text;
}

// 未舗装と記録された部分（未舗装の道も含める計算のファイルだけにある。全国の順位表では null のこともある）
const UNPAVED_KMH = 30; // 未舗装の部分の速度の上限（pipeline の UNPAVED_KMH と同じ値）
const hasUnpaved = (p) => (p.unpaved_share ?? 0) > 0;

// 許可制の道（一般の車は入れないが、バスなどは通る道）。区間の半分以上が許可制なら、印を付ける
const isPermit = (p) => (p.permit_share ?? 0) >= 0.5;
const permitChip = (p) => (isPermit(p) ? ` <span class="chip permit">許可制の道</span>` : "");

// 通行止めの区間につながる道。区間の端のすぐ先（50 m 以内）で、同じ路線が「通行不可・関係者のみ」と記録されている（closed_ahead）。
// 季節だけの通行止めや、ほかの道で抜けられる場合もあるので、順位からは外さず、印だけを出す。
// closed_ahead のない古いデータでは、印を出さない
const isClosedAhead = (p) => p.closed_ahead === true;
const closedChip = (p) => (isClosedAhead(p) ? ` <span class="chip closed">通行止めの区間につながる</span>` : "");

// ---- 道の幅 -----------------------------------------------------------

const NARROW_SHARE = 0.5; // 区間の長さのこの割合以上が 5.5 m 未満なら、「狭い道」の印を付ける
const km = (value) => `${value.toFixed(1)} km`;
// 区間の、幅の区分ごとの長さ [不明, 3 m 未満, 3〜5.5 m, 5.5〜13 m, 13 m 以上]。データがなければ null
// 全国の順位表では、区間ごとの width_km（JSON の文字列か、配列。なければ null / "null"）を使う
function segmentWidth(p) {
  // 走りにくさの区間の幅の表は、width.json にない（区間の幅は、区間の属性 narrow3_share などで出す）
  if (useDifficulty()) return null;
  if (isNational()) {
    if (!width) return null;
    let w = p.width_km;
    if (typeof w === "string") {
      try {
        w = JSON.parse(w);
      } catch {
        w = null;
      }
    }
    return Array.isArray(w) && w.length === 5 ? w : null;
  }
  return width?.segments?.[currentMode().suffix]?.[String(p.rank_peak ?? p.rank)] ?? null; // 幅の表は、並べ替える前の順位（揺れの強さの順）で引く
}
function isNarrow(p) {
  const w = segmentWidth(p);
  if (!w) return false;
  const total = w.reduce((sum, value) => sum + value, 0);
  return total > 0 && (w[1] + w[2]) / total >= NARROW_SHARE;
}
// カードの本体に出す、道の幅の短い 1 行（例：「道の幅：5.5 m 未満が 5.8 km（65%）」）
function widthLine(p) {
  const w = segmentWidth(p);
  if (!w) return "";
  const total = w.reduce((sum, value) => sum + value, 0);
  if (!(total > 0)) return "";
  const narrow = w[1] + w[2];
  return `<span><b>道の幅</b>：5.5 m 未満が ${km(narrow)}（${Math.round((narrow / total) * 100)}%）</span>`;
}
function pieceWidth(piece) {
  // 幅の区分は、線の属性（w）として、タイルに入っている（0 は不明）
  if (width?.labels && piece.properties?.w != null) return width.labels[piece.properties.w] ?? "不明";
  return null;
}

// 幅の区分を読み込み、区切りの線に、地物の状態として付ける（線の太さに使う）
// 未舗装の道も含めるときは、重ねた線（roads_unpaved）の幅の区分と、区間の幅（未舗装を含めた順位表の順位で引く）を
// width_unpaved.json から読む
async function loadWidth() {
  const fetchJson = (file) =>
    fetch(dataUrl(file))
      .then((response) => (response.ok && !(response.headers.get("content-type") ?? "").includes("text/html") ? response.json() : null))
      .catch(() => null);
  const unpaved = useUnpaved();
  const [loaded, loadedUnpaved] = await Promise.all([fetchJson("width.json"), unpaved ? fetchJson("width_unpaved.json") : null]);
  if (!loaded?.pieces) return;
  applyPieces("roads", loaded.pieces, () => {
    // 区間の幅の表は、表示している順位表に合うものを使う（width_unpaved.json がなければ、区間の幅は出さない）
    width = unpaved ? { ...loaded, segments: loadedUnpaved?.segments ?? null } : loaded;
    if (features.length) renderList(); // 順位表より先に届いたら、順位表が届いたときに描く
  });
  if (unpaved && loadedUnpaved?.pieces) applyPieces("roads_unpaved", loadedUnpaved.pieces);
}

// 区切りごとの幅の区分は、線の属性としてタイルに入っているので、ここでは読み終わった後の処理だけを行う
function applyPieces(source, pieces, after = null) {
  after?.();
}

// 外の地図（Google マップ、ストリートビュー）で開くリンク。lngLat は [経度, 緯度] か { lng, lat }
function outsideLinks(lngLat) {
  if (!lngLat) return "";
  const [lng, lat] = Array.isArray(lngLat) ? lngLat : [lngLat.lng, lngLat.lat];
  const point = `${lat.toFixed(6)},${lng.toFixed(6)}`;
  const maps = `https://www.google.com/maps/search/?api=1&query=${point}`;
  const pano = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${point}`;
  return (
    `<p class="outside"><a href="${escapeHtml(maps)}" target="_blank" rel="noopener">Google マップで見る</a>` +
    `<a href="${escapeHtml(pano)}" target="_blank" rel="noopener">ストリートビュー</a></p>`
  );
}

// ---- 左の列 -----------------------------------------------------------

function renderControls() {
  // 計算の細かい設定は、「設定」の中にまとめる。それぞれ、その県（全国）に計算があるときだけ出す
  $("mode-field").hidden = !hasLane;
  $("lane").checked = state.mode === "lane";
  $("unpaved-field").hidden = !unpavedAvailable();
  $("unpaved").checked = useUnpaved();
  $("long").checked = useLong();
  $("updown").value = useUdOrder() ? "order" : useUpdown() ? "1" : "";
  // 走りにくさのモードでは、設定は使わないので隠す（「長く続く揺れも数える」は、カーブならどの県でも使える）
  $("settings").hidden = useDifficulty();
  // モードの切り替え。カーブのほかに、走りにくさの計算がある県だけに出す
  const available = { curve: true, difficulty: difficultyAvailable() };
  $("view-field").hidden = !available.difficulty;
  for (const button of $("view-field").querySelectorAll("button[data-view]")) {
    button.hidden = !available[button.dataset.view];
    button.setAttribute("aria-pressed", String(button.dataset.view === currentView()));
  }
  // 順位表の見出し
  $("list-title").textContent = useDifficulty() ? "走りにくい道の順位" : useUdOrder() ? "アップダウンの順位" : "酔い道の順位";
  // 凡例。どちらのモードも、色の帯とその下の目盛り（走りにくさは、帯を 4 つのランクの色に区切る）
  const diff = useDifficulty();
  $("legend-name").textContent = diff ? "線の色：走りにくさ" : "線の色：揺れの強さ（m/s²）";
  $("legend").classList.toggle("steps", diff);
  const ticks = diff ? GRADES.map((letter) => GRADE_LABELS[letter]) : STOPS.map((stop, i, all) => `${stop}${i === all.length - 1 ? " 以上" : ""}`);
  $("ticks").innerHTML = ticks.map((text) => `<span>${text}</span>`).join("");
  // 県の切り替え（先頭に全国、そのあとは北から順に並べた選択肢）
  $("prefs").innerHTML = [{ key: NATIONAL, name: "全国" }, ...catalog.prefectures]
    .map((p) => `<option value="${escapeHtml(p.key)}" ${p.key === prefKey ? "selected" : ""}>${escapeHtml(p.name)}</option>`)
    .join("");
  updateUrl();
  document.title = `峠の通信簿（${isNational() ? "全国" : pref.name}）`;
}

function renderList() {
  $("count").textContent = `${features.length} 区間`;
  const list = $("ranking");
  list.replaceChildren();
  for (const feature of features) {
    const p = feature.properties;
    const item = document.createElement("li");
    const row = document.createElement("button");
    row.type = "button";
    row.className = p.rank <= TOP_N ? "row" : "row minor";
    row.dataset.rank = p.rank;
    row.innerHTML =
      `<span class="num">${p.rank}</span>` +
      `<span><span class="title">${escapeHtml(titleOf(p))}</span>` +
      `<span class="sub">${escapeHtml(isNational() ? `${p.pref_name}・${whereOf(p)}` : whereOf(p))}</span>` +
      // 走りにくさのモードでは、「狭い道」（width.json から引く印）の代わりに「幅 3 m 未満」（区間の属性から）を出す
      (useDifficulty() ? (isNarrow3(p) ? `<span class="chip narrow">幅 3 m 未満</span>` : "") : isNarrow(p) ? `<span class="chip narrow">狭い道</span>` : "") +
      permitChip(p) +
      (hasUnpaved(p) ? ` <span class="chip unpaved">未舗装を含む</span>` : "") +
      closedChip(p) +
      `</span>` +
      (useDifficulty()
        ? `<span class="score">${p.peak.toFixed(1)}<small>長さ ${Number(p.length_km).toFixed(1)} km</small></span>`
        : useUdOrder()
          ? `<span class="score">${p.ud_g == null ? "—" : `${p.ud_g.toFixed(1)}%`}<small>${p.ud_g == null ? "アップダウンの値なし" : "勾配の揺らぎ"}</small></span>`
        : useUpdown()
          ? `<span class="score">${useLong() ? Math.round(rankScore(p)) : rankScore(p).toFixed(2)}<small>${p.ud_factor ? `×${p.ud_factor.toFixed(2)} アップダウン` : "アップダウンの値なし"}</small></span>`
          : useLong()
          ? `<span class="score">${Math.round(p.msdv)}<small>酔いの量・${p.minutes} 分</small></span>`
          : `<span class="score">${scoreOf(p)}<small>m/s²・${p.length_km} km</small></span>`);
    // 一覧を作り直したとき（道の幅の読み込みのあとなど）も、選んでいる区間の印を保つ
    if (selected?.properties.rank === p.rank) row.setAttribute("aria-current", "true");
    row.addEventListener("click", (event) => {
      select(feature, { fit: true });
      if (event.detail === 0) { backTo = p.rank; $("close").focus(); } // キーボードで開いたとき
    });
    item.append(row);
    list.append(item);
  }
  // 区間を選んだあとに道の幅が届いたときは、詳細のカードにも道の幅を出し直す
  if (selected && lastDetail?.segment === selected && !$("detail").hidden) renderDetail(lastDetail.segment, lastDetail.piece, lastDetail.lngLat);
}

// ---- 選んだ道の詳細 ------------------------------------------------------

function pointList(q, piece) {
  // 走りにくさのモードでは、揺れの強さや速度は出さず、ランクと道の造りを出す
  if (useDifficulty()) return difficultyPointList(q, piece);
  const unpaved = (q.unpaved ?? 0) > 0;
  const record = q.tagged <= 0 ? "なし" : q.tagged >= 0.9 ? `${q.limit} km/h` : `一部（${sharePercent(q.tagged)}）`;
  const surfaceText = q.unpaved >= 0.995 ? "未舗装" : `一部が未舗装（${sharePercent(q.unpaved)}）`;
  return (
    `<dl class="point">` +
    `<dt>揺れの強さ</dt><dd>${Number(q[currentMode().property] ?? q.dose).toFixed(2)} m/s²</dd>` +
    `<dt>仮定した速度</dt><dd>${Math.round(q[currentMode().speed] ?? q.speed)} km/h</dd>` +
    (hasLane && q.one_lane != null ? `<dt>車線</dt><dd>${q.one_lane >= 0.5 ? "1 車線" : "2 車線以上"}</dd>` : "") +
    `<dt>制限速度の記録</dt><dd>${record}</dd>` +
    (unpaved ? `<dt>路面</dt><dd>${surfaceText}</dd>` : "") +
    (pieceWidth(piece) ? `<dt>道の幅</dt><dd>${pieceWidth(piece)}</dd>` : "") +
    `</dl>`
  );
}

// もう一方の速度の仮定での順位。押すと、その設定に切り替えて、同じ道を選ぶ
function otherModeBlock(p) {
  // 酔いの量で並べているときは、もう一方の設定での順位（揺れの強さの順位）とつながらないので出さない（全国は除く。全国は酔いの量どうし）
  if (!hasLane || (useLong() && !isNational()) || useUpdown() || useUdOrder()) return "";
  const otherKey = state.mode === "tag" ? "lane" : "tag";
  const rank = p[currentMode().otherRank];
  // 画面の「設定」の言い方に合わせる
  const label = otherKey === "lane" ? "「狭い道は遅めに走る」を入れると" : "「狭い道は遅めに走る」を外すと";
  if (rank == null) return `<p class="other">${label}、${isNational() ? `${catalog.national_top} 位より下` : "順位表の対象外"}</p>`;
  return `<p class="other">${label} <button type="button" class="cell" data-mode="${otherKey}" data-rank="${rank}">${rank} 位</button></p>`;
}

// lngLat は、区切りをクリックしたときの地点（外の地図のリンクに使う。なければ区間の真ん中の頂点）
let lastDetail = null; // いま出している詳細（道の幅を読み込んだあとに、出し直すため）
function renderDetail(segment, piece, lngLat = null) {
  lastDetail = segment || piece ? { segment, piece, lngLat } : null;
  let html = "";
  if (segment) {
    const p = segment.properties;
    html +=
      `<div class="top"><span class="rank">${p.rank} 位</span><div><h3>${escapeHtml(titleOf(p))}</h3>` +
      `<p class="where">${escapeHtml(isNational() ? `${p.pref_name}・${whereOf(p)}` : whereOf(p))}・${features.length} 区間中` +
      (hasUnpaved(p) ? ` <span class="chip unpaved">未舗装を含む</span>` : "") +
      permitChip(p) +
      closedChip(p) +
      `</p></div></div>` +
      `<dl class="facts">` +
      (useDifficulty()
        ? // 走りにくさのモード。速度の仮定がないので、所要時間は出さない
          `<div><dt>走りにくさの点</dt><dd>${p.peak.toFixed(1)}</dd></div>` +
          `<div><dt>長さ</dt><dd>${Number(p.length_km).toFixed(1)} <small>km</small></dd></div>`
        : useLong()
        ? `<div><dt>酔いの量</dt><dd>${Math.round(p.msdv)}</dd></div>` +
          `<div><dt>いちばん揺れる 5 分</dt><dd>${scoreOf(p)} <small>m/s²</small></dd></div>` +
          `<div><dt>長さ・揺れていた時間</dt><dd>${p.length_km} <small>km・約 ${p.minutes} 分（${p.speed_kmh} km/h）</small></dd></div>`
        : `<div><dt>揺れの強さ</dt><dd>${scoreOf(p)} <small>m/s²</small></dd></div>` +
          `<div><dt>長さ</dt><dd>${p.length_km} <small>km</small></dd></div>` +
          `<div><dt>所要時間</dt><dd>約 ${p.minutes} <small>分・平均 ${p.speed_kmh} km/h</small></dd></div>`) +
      `</dl>` +
      // 区間の道の形と高さを、別の窓で再現する（replay.js）
      `<p><button type="button" class="replay-open">▶ 再現</button></p>` +
      (useUpdown() || useUdOrder() ? updownLine(p) : "") +
      (useDifficulty() ? difficultyFeatures(p) : "") +
      `<div class="meta">${widthLine(p)}${outsideLinks(piece && lngLat ? lngLat : midpoint(segment))}</div>` +
      (piece ? `<div class="lower"><h4>クリックした地点</h4>${pointList(piece.properties, piece)}</div>` : "") +
      // 計算を確かめたい人向けの内容（速度の上限、もう一方の設定での順位）は、押したときだけ出す。どの道でも同じ説明は README に書く
      (useDifficulty() ? "" : `<details class="more"><summary>計算のくわしい内容</summary><p>速度の上限：${recordSentence(p)}</p>${otherModeBlock(p)}</details>`);
  } else if (piece) {
    const q = piece.properties;
    html +=
      `<div class="top"><span class="rank none">順位表の対象外</span><div><h3>${escapeHtml(routeLabel(q))}</h3></div></div>` +
      `<div class="lower"><h4>クリックした地点</h4>${pointList(q, piece)}</div>` +
      `<div class="meta">${outsideLinks(lngLat)}</div>`;
  }
  $("detail-body").innerHTML = html;
  $("detail").hidden = !html;
  if (html) keepDetailInside();
  const replayButton = $("detail-body").querySelector("button.replay-open");
  if (replayButton && segment) {
    replayButton.addEventListener("click", async () => {
      const { openReplay } = await import("./replay.js"); // 押したときだけ読み込む
      const p = segment.properties;
      // 前もって計算した値は、県の順位表の、並べ替える前の順位で引く
      const values = {
        pref: isNational() ? p.pref : prefKey,
        key: useDifficulty() ? "difficulty" : (isNational() ? p.ud_key : currentMode().suffix + variant()) || "base",
        rank: isNational() ? p.pref_rank : p.rank_peak ?? p.rank,
      };
      openReplay(segment, `${p.rank} 位　${titleOf(p)}（${isNational() ? `${p.pref_name}・` : ""}${whereOf(p)}）`, { values });
    });
  }
  for (const button of $("detail-body").querySelectorAll("button.cell[data-mode]")) {
    button.addEventListener("click", () => setMode(button.dataset.mode, Number(button.dataset.rank)));
  }
}

function clearSelection() {
  selected = null;
  pin?.remove();
  pin = null;
  map.getSource("selected")?.setData(EMPTY);
  for (const marker of badges.values()) marker.getElement().classList.remove("current");
  for (const row of $("ranking").querySelectorAll('[aria-current="true"]')) row.removeAttribute("aria-current");
  $("detail").hidden = true;
  updateUrl(); // 閉じたら、URL から区間を消す
}

// 区間を選ぶ。線と番号を強調し、一覧の行に印を付け、詳細を出す
// カードを開くと、戻るボタンで閉じられるように、履歴を 1 つ足す（URL の seg で開いたときなど、push が false なら足さない）
function select(segment, { fit = false, piece = null, lngLat = null, push = true } = {}) {
  clearSelection();
  if (push && !history.state?.card) history.pushState({ card: true }, "");
  selected = segment;
  if (segment) {
    const rank = segment.properties.rank;
    map.getSource("selected").setData({ type: "FeatureCollection", features: [segment] });
    badges.get(rank)?.getElement().classList.add("current");
    const row = $("ranking").querySelector(`[data-rank="${rank}"]`);
    row?.setAttribute("aria-current", "true");
    row?.scrollIntoView({ block: "nearest" });
  }
  if (piece && lngLat) {
    const element = document.createElement("div");
    element.className = "pin";
    pin = new maplibregl.Marker({ element }).setLngLat(lngLat).addTo(map);
  }
  renderDetail(segment, piece, lngLat);
  if (segment && fit) {
    const bounds = new maplibregl.LngLatBounds();
    segment.geometry.coordinates.forEach((c) => bounds.extend(c));
    map.fitBounds(bounds, { padding: isPhone() ? 30 : { top: 70, bottom: cardSpace(), left: 70, right: 70 }, maxZoom: 14 });
  }
  updateUrl(); // 選んだ区間の順位を URL に残す
}

// カードを閉じる。開いたときに足した履歴があれば、戻ることで閉じる（popstate で clearSelection を呼ぶ）
let backTo = null; // キーボードで開いた一覧の行の順位。閉じたら、その行に戻す
function closeCard() {
  if (history.state?.card) history.back();
  else if (!$("detail").hidden) { clearSelection(); restoreFocus(); }
}
function restoreFocus() {
  if (backTo != null) $("ranking").querySelector(`[data-rank="${backTo}"]`)?.focus();
  backTo = null;
}
window.addEventListener("popstate", () => {
  if (!map) return;
  const q = new URLSearchParams(location.search), feature = byRank.get(Number(q.get("seg")));
  // 「進む」で戻ってきたとき。設定が変わっていれば順位の意味が違うので、開かない
  if (history.state?.card && feature && (q.get("speed") ?? "lane") === state.mode) select(feature, { fit: true, push: false });
  else { clearSelection(); restoreFocus(); }
});

// ---- アップダウン（試作） ----

// 全都道府県の、順位表の区間ごとの勾配の揺らぎ（data/out/updown.json。pipeline/13_updown_all.py でまとめる）。一度だけ読む
let updownTable;
async function loadUpdown() {
  if (updownTable === undefined) updownTable = await fetch("./data/updown.json").then((r) => (r.ok && !(r.headers.get("content-type") ?? "").includes("text/html") ? r.json() : null)).catch(() => null);
  return updownTable;
}
// 詳細の、アップダウンの 1 行
function updownLine(p) {
  if (p.ud_g == null) return `<p class="other">アップダウン: 値なし</p>`;
  const g = `勾配の揺らぎ <b>${p.ud_g.toFixed(1)}%</b>`;
  if (useUdOrder()) return `<p class="other">アップダウン: ${g}</p>`;
  return `<p class="other">アップダウン: ${g} → ×${p.ud_factor.toFixed(2)}（${useLong() ? `酔いの量 ${Math.round(p.msdv)} → ${Math.round(rankScore(p))}` : `${scoreOf(p)} → ${rankScore(p).toFixed(2)} m/s²`}）</p>`;
}

// ---- 順位表の読み込み ----------------------------------------------------

// 区間の線の長さの真ん中（公開データの線は、まっすぐな所の点を間引いてあるので、点の数の真ん中は使わない）
function midpoint(feature) {
  const g = feature.geometry, ls = g.type === "MultiLineString" ? g.coordinates : [g.coordinates];
  const m = (a, b) => Math.hypot((b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180), b[1] - a[1]);
  let left = ls.reduce((s, ln) => s + ln.slice(1).reduce((t, c, i) => t + m(ln[i], c), 0), 0) / 2;
  for (const ln of ls) for (let i = 1; i < ln.length; i++) {
    const d = m(ln[i - 1], ln[i]);
    if (d >= left && d > 0) { const t = left / d; return [ln[i - 1][0] + (ln[i][0] - ln[i - 1][0]) * t, ln[i - 1][1] + (ln[i][1] - ln[i - 1][1]) * t]; }
    left -= d;
  }
  return ls[0][0];
}

// 順位表の区間を読み込み、区間の縁取り、両端、番号、一覧を作る。
// keepRank を渡すと、読み込んだあとに、その順位の区間を選ぶ
async function loadSegments(keepRank = null) {
  const token = ++loadToken;
  // 新しい順位表が届くまで、前の設定の区間・番号・一覧を消しておく
  clearSelection();
  features = [];
  byRank = new Map();
  for (const marker of badges.values()) marker.remove();
  badges = new Map();
  map.getSource("segments").setData(EMPTY);
  map.getSource("ends").setData(EMPTY);
  $("ranking").replaceChildren();
  $("count").textContent = "読み込み中…";
  const collection = await fetch(segmentsUrl()).then((response) => (response.ok ? response.json() : null)).catch(() => null);
  if (token !== loadToken) return; // 読み込み中に、別の設定が選ばれた
  if (!collection) { $("count").textContent = "読み込めませんでした"; return; }
  features = collection.features;
  // 酔いの量（区間の揺れの強さ × √揺れていた時間）。都道府県の順位表は、選ばれていればその順に並べ替えて、順位を付け直す
  for (const f of features) { const p = f.properties; if (p.msdv == null && p.mean != null && p.minutes != null) p.msdv = Math.round(Number(p.mean) * Math.sqrt(Number(p.minutes) * 60) * 10) / 10; }
  // アップダウン（勾配の揺らぎ）を付ける。都道府県では、区間のもとの順位（揺れの強さの順）で引く。全国では、区間の県と県の中の順位で引く
  if (useUpdown() || useUdOrder()) {
    const table = await loadUpdown();
    if (token !== loadToken) return;
    const key = currentMode().suffix + variant();
    for (const f of features) {
      const p = f.properties;
      // 全国では、区間ごとの見出し（ud_key。未舗装を含める計算がない県は、ふだんの順位表の見出し）で引く
      const item = table?.[isNational() ? p.pref : prefKey]?.[(isNational() ? p.ud_key : null) ?? key]?.[String(isNational() ? p.pref_rank : p.rank)];
      p.ud_g = item?.[0] ?? null; p.ud_share10 = item?.[1] ?? null; p.ud_struct = item?.[2] ?? null;
      p.ud_factor = p.ud_g == null ? null : 1 + p.ud_g / UPDOWN_FULL;
    }
  }
  // 並べ替えて、順位を付け直す（酔いの量の順の都道府県と、アップダウンも数えるとき）。全国は、読み込んだ上位 100 の中で並べ替える
  if ((useLong() && !isNational()) || useUpdown() || useUdOrder()) {
    features.sort((a, b) => rankScore(b.properties) - rankScore(a.properties) || a.properties.rank - b.properties.rank);
    features.forEach((f, i) => { f.properties.rank_peak = f.properties.rank_peak ?? f.properties.rank; f.properties.rank = i + 1; });
  }
  byRank = new Map(features.map((feature) => [feature.properties.rank, feature]));

  map.getSource("segments").setData(collection);
  map.getSource("ends").setData({
    type: "FeatureCollection",
    features: features.flatMap((feature) => {
      const coords = feature.geometry.coordinates;
      return [coords[0], coords[coords.length - 1]].map((c) => ({ type: "Feature", geometry: { type: "Point", coordinates: c }, properties: { minor: feature.properties.rank > TOP_N } }));
    }),
  });

  badges = new Map(
    features.map((feature) => {
      const p = feature.properties;
      const badge = document.createElement("button");
      badge.type = "button";
      badge.className = p.rank <= TOP_N ? "badge" : "badge minor";
      badge.textContent = p.rank;
      badge.title = `${p.rank} 位 ${titleOf(p)}`;
      badge.addEventListener("click", (event) => {
        event.stopPropagation();
        select(feature);
      });
      return [p.rank, new maplibregl.Marker({ element: badge }).setLngLat(midpoint(feature)).addTo(map)];
    }),
  );
  renderList();
  // ページを開いたときに URL で選ばれていた区間（seg）は、最初の順位表でだけ使う
  if (keepRank == null && pendingSeg != null) keepRank = pendingSeg;
  pendingSeg = null;
  if (keepRank != null && byRank.has(keepRank)) select(byRank.get(keepRank), { fit: true, push: false });
  else updateUrl(); // 順位表にない seg は、URL から消す
}

// 速度の仮定を切り替える。色分けと順位表を入れ替える
function setMode(modeKey, keepRank = null) {
  state.mode = modeKey;
  renderControls();
  // 重ねた未舗装の線（roads_unpaved）も、roads と同じように描き替える
  for (const layer of ["roads", "roads_unpaved"]) {
    if (!map.getLayer(layer)) continue;
    if (filterNationalRoads()) map.setFilter(layer, nationalRoadsFilter());
    map.setPaintProperty(layer, "line-color", colorExpression());
    map.setLayoutProperty(layer, "line-sort-key", sortKeyExpression());
  }
  return loadSegments(keepRank);
}

// ---- 操作 -------------------------------------------------------------

// 都道府県の一覧を読み込んでから、地図と左の列を作る（top-level await を使わず、関数の中で待つ）
async function start() {
  catalog = await fetch("./data/prefectures.json")
    .then((response) => (response.ok ? response.json() : null))
    .catch(() => null);
  if (!catalog?.prefectures?.length) {
    $("count").textContent = "読み込めませんでした";
    return;
  }
  prefByKey = Object.fromEntries(catalog.prefectures.map((p) => [p.key, p]));
  const requested = params.get("pref");
  prefKey = pick(prefByKey, requested, NATIONAL); // 何も選ばれていなければ全国
  pref = isNational() ? null : prefByKey[prefKey];
  // 全国の表示では、色分けは上位の区間だけに出る。その説明を凡例に添える
  document.body.classList.toggle("national", isNational());
  $("legend-note").hidden = !isNational();
  // 走りにくさが選ばれていても、この県（全国）になければカーブで表示し、seg は使わない
  if (state.view === "difficulty" && !difficultyAvailable()) pendingSeg = null;
  // 走りにくさのある県では、計算のまとめ（ランクごとの長さの割合など）を読む。凡例に使う
  // 全国の表示には、まとめのファイルがない（未舗装を含めたかは県によって違うので、その一文は出さない）
  if (difficultyAvailable()) {
    difficultyInfo = isNational()
      ? null
      : await fetch(dataUrl("difficulty.json"))
          .then((response) => (response.ok && !(response.headers.get("content-type") ?? "").includes("text/html") ? response.json() : null))
          .catch(() => null);
  }
  map = createMap();
  // スマホの幅では、出典を最初から「i」のボタンに畳んでおく（開いたままだと、地図の下を 3 行ほど隠すため）。押すと開く
  if (isPhone()) map.once("load", () => document.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show"));
  map.addControl(new maplibregl.NavigationControl(), "top-right");
  map.addControl(new maplibregl.ScaleControl(), "bottom-right");

  renderControls();
  $("lane").addEventListener("change", (event) => {
    pendingSeg = null; // 読み込み中に切り替えたら、URL の順位は別の設定の物なので使わない
    setMode(event.target.checked ? "lane" : "tag");
  });
  // モード（カーブ、走りにくさ）の切り替えは、地図のソース（出典）と順位表が変わるので、ページを読み込み直す。順位の意味が変わるので seg は消す
  for (const button of $("view-field").querySelectorAll("button[data-view]")) {
    button.addEventListener("click", () => {
      const view = button.dataset.view;
      if (view === currentView()) return;
      location.search = `?${queryOf(prefKey, state.mode, state.unpaved, null, view)}`;
    });
  }
  // 「設定」を開いているかどうかは、ページを読み込み直しても保つ（未舗装の切り替えは、読み込み直すため）
  $("settings").open = sessionStorage.getItem("sick-roads:settings") === "open";
  $("settings").addEventListener("toggle", () => sessionStorage.setItem("sick-roads:settings", $("settings").open ? "open" : "closed"));
  $("prefs").addEventListener("change", (event) => {
    location.search = `?${queryOf(event.target.value)}`;
  });
  // 「未舗装の道も含める」の切り替えは、読み込むファイルと地図のソースが変わるので、県の切り替えと同じくページを読み込み直す
  // 「長く続く揺れも数える」は、順位の意味が変わるので、ページを読み込み直す（seg は消す）
  // 「アップダウンも数える」も、順位が変わるので、ページを読み込み直す（seg は消す）
  $("updown").addEventListener("change", (event) => {
    location.search = `?${queryOf(prefKey, state.mode, state.unpaved, null, state.view, state.long, event.target.value)}`;
  });
  $("long").addEventListener("change", (event) => {
    location.search = `?${queryOf(prefKey, state.mode, state.unpaved, null, state.view, event.target.checked)}`;
  });
  $("unpaved").addEventListener("change", (event) => {
    location.search = `?${queryOf(prefKey, state.mode, event.target.checked)}`;
  });
  setupLayout(() => map);
  // 地図の説明は、「?」を押したときだけ出す
  $("help").addEventListener("click", () => {
    const open = $("help-body").hidden;
    $("help-body").hidden = !open;
    $("help").setAttribute("aria-expanded", String(open));
  });
  $("close").addEventListener("click", closeCard);
  document.addEventListener("keydown", (event) => {
    // 再現の窓が開いているときの Esc は、窓だけを閉じる（下のカードは残す）
    if (event.key === "Escape" && !document.querySelector("dialog[open]")) closeCard();
  });
  // ブラウザの「戻る」「進む」で、前の表示がそのまま戻ったときは、選択欄やチェックの状態を、表示している県と設定に合わせ直す
  // （切り替える前に選んだ値が残り、表示と食い違うため）
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) renderControls();
  });

  // 区切りの線は都道府県の表示だけにある。未舗装の道も含めるときは、重ねた線（roads_unpaved）もある
  const roadLayers = !isNational() && useUnpaved() ? ["roads_unpaved", "roads"] : ["roads"];
  const lineLayers = [...roadLayers, "segments"];

  // 背景の地図のタイルを待たずに始める（地理院のサーバーが遅くても、順位表と道の線を先に出す）
  map.once("style.load", () => {
    // 車線の数で調整した結果は、ない県もある。なければ、切り替えを出さない
    hasLane = isNational() || pref.segments_lane != null;
    if (!hasLane) {
      // 車線の数で調整した結果がない県で speed=lane が来たら、順位の意味が違うので seg も使わない
      // （走りにくさのモードでは、速度の仮定を使わないので、seg はそのまま使う）
      if (state.mode !== "tag" && !useDifficulty()) pendingSeg = null;
      state.mode = "tag";
    }
    // 全国の表示では、道の幅は区間ごとの width_km と、一覧の出典（width）を使う
    if (isNational()) width = catalog.width ?? null;
    setMode(state.mode);
    if (!isNational()) loadWidth();

    const updateBadges = () => document.body.classList.toggle("zoomed-out", map.getZoom() < MINOR_BADGE_ZOOM);
    map.on("zoom", updateBadges);
    updateBadges();

    // 線をクリックしたら、その場所の区間（あれば）と、500 m の区切りの値を出す
    map.on("click", (event) => {
      const { x, y } = event.point;
      const box = [[x - 5, y - 5], [x + 5, y + 5]];
      const hit = map.queryRenderedFeatures(box, { layers: ["segments"] })[0];
      // 重ねた線と下の線が重なるところでは、上に描いた線（重ねた未舗装の線）を使う
      const piece = map.queryRenderedFeatures(box, { layers: roadLayers })[0];
      if (isNational() && !hit) return; // 全国の表示の線は、上位の区間の部分だけ
      if (!hit && !piece) return;
      // 描画用に切り分けられた線ではなく、区間全体の線を使う
      select(hit ? byRank.get(hit.properties.rank) : null, { piece, lngLat: event.lngLat });
    });
  });
  for (const layer of lineLayers) {
    map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
  }
}

start();
