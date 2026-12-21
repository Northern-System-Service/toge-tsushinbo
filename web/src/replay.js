// 区間の「再現」：順位表の区間を取り出し、道の高さから下へ垂らした「カーテン」で、
// 上り下りとカーブを見せる。カーテンは今いる所の近く（後ろ 1 km 〜 前 1.5 km）だけを描き、下の帯で区間全体を見せる。
//
// 値の出どころ
// - 速さ・横の揺れ・カーブ：pipeline/14_replay.py で計算し、15_replay_pack.py で県ごとにまとめた data/replay/<県>.bin
//   （順位の計算と同じ、速さの決め方・カーブ手前の減速。10 m ごと）。無いときは、道の形から簡単に計算する
// - 高さ：国土地理院の標高タイル（10 m、dem_png のズーム 14）を、見る人のブラウザが地理院から直接読む（加工した値は配らない）。
//   橋・トンネルは地面の高さなので、前後の高さを直線でつなぐ。200 m でならしてから勾配を出す
// 勾配は、10 m の標高では ±2〜3% ほどの誤差があるので、数字ではなく段階（緩い・やや急・急）で出す。

const DEM_URL = "https://cyberjapandata.gsi.go.jp/xyz/dem_png/14/{x}/{y}.png";
const STEP = 10; // 点の間隔 [m]
// 再生の倍速の選択肢。最初は、区間全体が TARGET_SECONDS 以内で終わる、いちばん遅い倍速にする
const SPEEDS = [5, 10, 20, 30, 60, 120];
const TARGET_SECONDS = 120;
const R_EARTH = 6371008.8;
const BACK = 1000, AHEAD = 1500; // カーテンに描く範囲 [m]
const A_MAX = 3; // 横の揺れの色の上限 [m/s²]（順位の計算の上限と同じ）

// ---- 小さな道具 ----
// 移動平均（窓 win [m]）。値のない所は飛ばす
const smooth = (a, win) => {
  const h = Math.floor(Math.max(1, Math.round(win / STEP)) / 2);
  const out = new Array(a.length);
  let s = 0, c = 0;
  for (let i = 0; i < Math.min(a.length, h); i++) if (Number.isFinite(a[i])) { s += a[i]; c++; }
  for (let i = 0; i < a.length; i++) {
    const add = i + h, drop = i - h - 1;
    if (add < a.length && Number.isFinite(a[add])) { s += a[add]; c++; }
    if (drop >= 0 && Number.isFinite(a[drop])) { s -= a[drop]; c--; }
    out[i] = c ? s / c : NaN;
  }
  return out;
};
const minOf = (a) => a.reduce((m, v) => (Number.isFinite(v) && v < m ? v : m), Infinity);
const maxOf = (a) => a.reduce((m, v) => (Number.isFinite(v) && v > m ? v : m), -Infinity);
// 値のない所（NaN）を、前後の値で直線につなぐ（端は近い値をのばす）
function fillGaps(z) {
  const out = z.slice();
  const known = [];
  for (let i = 0; i < out.length; i++) if (Number.isFinite(out[i])) known.push(i);
  if (!known.length) return out.fill(0);
  for (let i = 0; i < known[0]; i++) out[i] = out[known[0]];
  for (let i = known[known.length - 1] + 1; i < out.length; i++) out[i] = out[known[known.length - 1]];
  for (let k = 1; k < known.length; k++) {
    const p = known[k - 1], q = known[k];
    for (let j = p + 1; j < q; j++) out[j] = out[p] + ((out[q] - out[p]) * (j - p)) / (q - p);
  }
  return out;
}
function canvas2d(w, h) {
  if (typeof OffscreenCanvas !== "undefined") return new OffscreenCanvas(w, h).getContext("2d", { willReadFrequently: true });
  const c = document.createElement("canvas"); // 古いブラウザ向け
  c.width = w;
  c.height = h;
  return c.getContext("2d");
}

// ---- 区間の点と値 ----
function lineCoords(geometry) {
  return geometry.type === "MultiLineString" ? geometry.coordinates.flat() : geometry.coordinates;
}
// 区間の真ん中を原点にした、東向き・北向きの距離 [m]
function localXY(lon, lat) {
  const i = Math.floor(lon.length / 2);
  const lat0 = (lat[i] * Math.PI) / 180;
  return lon.map((x, k) => [((x - lon[i]) * Math.PI) / 180 * R_EARTH * Math.cos(lat0), ((lat[k] - lat[i]) * Math.PI) / 180 * R_EARTH]);
}
// 14_replay.py の値がないときの、簡単な計算（10 m ごとに打ち直し、向きの変わり方から曲がり具合。
// 速さは区間の平均で、横の揺れが A_MAX を超えないように落とす）
// limitAt(経度, 緯度) が上限の速さ [km/h] を返すときは、それを使い、カーブの手前の減速（1.5 m/s²）と出口の加速（1.0 m/s²）も入れる
// （順位の計算の速さの決め方 waveform.py に近づける。交差点の扱いなどは入っていない）
export function fallbackValues(feature, limitAt = null) {
  const c = lineCoords(feature.geometry);
  const xy0 = localXY(c.map((q) => q[0]), c.map((q) => q[1]));
  const cum = [0];
  for (let i = 1; i < xy0.length; i++) cum.push(cum[i - 1] + Math.hypot(xy0[i][0] - xy0[i - 1][0], xy0[i][1] - xy0[i - 1][1]));
  const lon = [], lat = [];
  let j = 1;
  for (let s = 0; s <= cum[cum.length - 1]; s += STEP) {
    while (j < cum.length - 1 && cum[j] < s) j++;
    const t = (s - cum[j - 1]) / Math.max(cum[j] - cum[j - 1], 1e-9);
    lon.push(c[j - 1][0] + (c[j][0] - c[j - 1][0]) * t);
    lat.push(c[j - 1][1] + (c[j][1] - c[j - 1][1]) * t);
  }
  const xy = localXY(lon, lat);
  const head = xy.map((_, i) => { const p = xy[Math.max(0, i - 1)], q = xy[Math.min(xy.length - 1, i + 1)]; return Math.atan2(q[1] - p[1], q[0] - p[0]); });
  const k = smooth(head.map((_, i) => {
    let d = head[Math.min(head.length - 1, i + 2)] - head[Math.max(0, i - 2)];
    while (d > Math.PI) d -= 2 * Math.PI;
    while (d < -Math.PI) d += 2 * Math.PI;
    return d / (4 * STEP);
  }), 30);
  const vAvg = (Number(feature.properties.speed_kmh) || 40) / 3.6;
  const ms = k.map((x, i) => Math.min(limitAt ? (Number(limitAt(lon[i], lat[i])) || 60) / 3.6 : vAvg, Math.sqrt(A_MAX / Math.max(Math.abs(x), 1e-6))));
  if (limitAt) {
    for (let i = 1; i < ms.length; i++) ms[i] = Math.min(ms[i], Math.sqrt(ms[i - 1] ** 2 + 2 * 1.0 * STEP)); // 出口の加速
    for (let i = ms.length - 2; i >= 0; i--) ms[i] = Math.min(ms[i], Math.sqrt(ms[i + 1] ** 2 + 2 * 1.5 * STEP)); // 手前の減速
  }
  const v = ms.map((x) => x * 3.6);
  const a = k.map((x, i) => ms[i] ** 2 * x);
  return { lon, lat, v, a, s: [], simple: true };
}

// 前もって計算した値を読む。<県>.json で位置を調べ、<県>.bin から、その区間の分だけを読む（15_replay_pack.py の形）
const indexes = new Map();
async function packedValues({ pref, key, rank }, signal) {
  if (!indexes.has(pref)) {
    const r = await fetch(`./data/replay/${pref}.json`, { signal });
    indexes.set(pref, r.ok && !(r.headers.get("content-type") ?? "").includes("text/html") ? await r.json() : {});
  }
  const at = indexes.get(pref)[key]?.[String(rank)];
  if (!at) return null;
  const [start, size] = at;
  const r = await fetch(`./data/replay/${pref}.bin`, { signal, headers: { Range: `bytes=${start}-${start + size - 1}` } });
  if (!r.ok) return null;
  let body = await r.blob();
  if (r.status === 200) body = body.slice(start, start + size); // 一部だけを返せないサーバーでは、全体から切り出す
  const [lon, lat, v, a, s] = await new Response(body.stream().pipeThrough(new DecompressionStream("gzip"))).json();
  const values = (deltas, scale) => { let sum = 0; return deltas.map((d) => (sum += d) / scale); };
  return { lon: values(lon, 1e5), lat: values(lat, 1e5), v: values(v, 10), a: values(a, 100), s };
}

// 橋・トンネルの点の範囲 [[始め, 終わり], …]。lines は橋・トンネルの線（緯度経度の点の並び）の配列。
// 線から STRUCT_M 以内の点を、橋・トンネルとみなす（pipeline/14_replay.py と同じ決め方）
const STRUCT_M = 12;
function structureRuns(lon, lat, lines) {
  const N = lon.length;
  if (!N || !lines?.length) return [];
  const lat0 = (lat[Math.floor(N / 2)] * Math.PI) / 180, lon0 = lon[Math.floor(N / 2)], latc = lat[Math.floor(N / 2)];
  const kx = (Math.PI / 180) * R_EARTH * Math.cos(lat0), ky = (Math.PI / 180) * R_EARTH;
  const P = (x, y) => [(x - lon0) * kx, (y - latc) * ky];
  // 50 m の升目に、線の各辺を入れる（区間の近くの線だけ）
  const CELL = 50, grid = new Map();
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const pts = lon.map((x, i) => { const q = P(x, lat[i]); minX = Math.min(minX, q[0]); maxX = Math.max(maxX, q[0]); minY = Math.min(minY, q[1]); maxY = Math.max(maxY, q[1]); return q; });
  for (const line of lines) {
    for (let k = 1; k < line.length; k++) {
      const a = P(line[k - 1][0], line[k - 1][1]), b = P(line[k][0], line[k][1]);
      if (Math.max(a[0], b[0]) < minX - STRUCT_M || Math.min(a[0], b[0]) > maxX + STRUCT_M || Math.max(a[1], b[1]) < minY - STRUCT_M || Math.min(a[1], b[1]) > maxY + STRUCT_M) continue;
      const x0 = Math.floor((Math.min(a[0], b[0]) - STRUCT_M) / CELL), x1 = Math.floor((Math.max(a[0], b[0]) + STRUCT_M) / CELL);
      const y0 = Math.floor((Math.min(a[1], b[1]) - STRUCT_M) / CELL), y1 = Math.floor((Math.max(a[1], b[1]) + STRUCT_M) / CELL);
      for (let gx = x0; gx <= x1; gx++) for (let gy = y0; gy <= y1; gy++) { const key = `${gx}:${gy}`; if (!grid.has(key)) grid.set(key, []); grid.get(key).push([a, b]); }
    }
  }
  const near = (q) => (grid.get(`${Math.floor(q[0] / CELL)}:${Math.floor(q[1] / CELL)}`) ?? []).some(([a, b]) => {
    const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
    const t = l2 ? Math.max(0, Math.min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / l2)) : 0;
    return Math.hypot(a[0] + t * dx - q[0], a[1] + t * dy - q[1]) <= STRUCT_M;
  });
  const runs = [];
  let start = -1;
  pts.forEach((q, i) => {
    const hit = near(q);
    if (hit && start < 0) start = i;
    if (!hit && start >= 0) { runs.push([start, i - 1]); start = -1; }
  });
  if (start >= 0) runs.push([start, N - 1]);
  return runs;
}

// ---- 高さ（地理院の標高PNG。読むタイルを先に集めて、まとめて取る） ----
async function loadHeights(lon, lat, signal, progress) {
  const n = 2 ** 14 * 256;
  const px = lon.map((x) => ((x + 180) / 360) * n - 0.5);
  const py = lat.map((y) => ((1 - Math.asinh(Math.tan((y * Math.PI) / 180)) / Math.PI) / 2) * n - 0.5);
  const keys = new Set();
  for (let i = 0; i < px.length; i++) for (const dx of [0, 1]) for (const dy of [0, 1]) keys.add(`${Math.floor((Math.floor(px[i]) + dx) / 256)}/${Math.floor((Math.floor(py[i]) + dy) / 256)}`);
  const tiles = new Map();
  let done = 0, failed = 0;
  await Promise.all([...keys].map(async (key) => {
    const [x, y] = key.split("/");
    try {
      const r = await fetch(DEM_URL.replace("{x}", x).replace("{y}", y), { signal });
      if (!r.ok) throw new Error(String(r.status));
      const bmp = await createImageBitmap(await r.blob());
      const ctx = canvas2d(256, 256);
      ctx.drawImage(bmp, 0, 0);
      const d = ctx.getImageData(0, 0, 256, 256).data;
      const h = new Float32Array(65536);
      for (let i = 0; i < 65536; i++) {
        const v = d[i * 4] * 65536 + d[i * 4 + 1] * 256 + d[i * 4 + 2];
        h[i] = v === 8388608 ? NaN : (v < 8388608 ? v : v - 16777216) * 0.01;
      }
      tiles.set(key, h);
    } catch (e) {
      if (signal.aborted) throw e;
      failed++;
    }
    done++;
    progress(done, keys.size);
  }));
  const z = px.map((x, i) => {
    const x0 = Math.floor(x), y0 = Math.floor(py[i]), ax = x - x0, ay = py[i] - y0;
    let s = 0;
    for (const [dx, dy, w] of [[0, 0, (1 - ax) * (1 - ay)], [1, 0, ax * (1 - ay)], [0, 1, (1 - ax) * ay], [1, 1, ax * ay]]) {
      const gx = x0 + dx, gy = y0 + dy, t = tiles.get(`${Math.floor(gx / 256)}/${Math.floor(gy / 256)}`);
      s += (t ? t[(gy % 256) * 256 + (gx % 256)] : NaN) * w;
    }
    return s;
  });
  return { z, failed, total: keys.size };
}

function gradeWord(g) {
  const m = Math.abs(g);
  if (m < 1.5) return "ほぼ平ら";
  return `${m < 5 ? "緩い" : m < 8 ? "やや急な" : "急な"}${g > 0 ? "上り" : "下り"}`;
}
// 横の揺れの大きさで、カーテンの面を塗る（1 色の濃さ。薄い灰 → 濃い紫）
function curveColor(acc) {
  const t = Math.min(1, Math.abs(acc) / A_MAX);
  const mix = (p, q) => Math.round(p + (q - p) * t);
  return `rgba(${mix(214, 92)},${mix(208, 52)},${mix(200, 140)},${(0.35 + 0.5 * t).toFixed(2)})`;
}

// ---- 窓 ----
let openDialog = null;

// opts.values: 前もって計算した値のありか { pref: 県, key: 順位表の見出し, rank: 県の中の、並べ替える前の順位 }（無ければ、その場で計算する）、opts.limitAt: 値が無いときの上限の速さ、
// opts.allowDem: false なら高さ（地理院の標高）を読まない（自分の道のページ。公開版にはないで「背景の地図を出さない」とき。通った所を外に伝えないため）
export async function openReplay(feature, title, opts = {}) {
  openDialog?.close(); // 重ねて開かない
  const p = feature.properties;
  const controller = new AbortController();
  const dialog = document.createElement("dialog");
  dialog.className = "replay";
  dialog.innerHTML =
    `<div class="replay-head"><h3></h3><button type="button" class="replay-close" aria-label="閉じる">×</button></div>` +
    `<div class="replay-views" role="group" aria-label="見る向き"><button type="button" data-view="side" aria-pressed="true">横から</button><button type="button" data-view="oblique" aria-pressed="false">斜め</button><button type="button" data-view="top" aria-pressed="false">上から</button><button type="button" data-view="driver" aria-pressed="false">運転席</button></div>` +
    `<canvas class="curtain" role="img" aria-label="今いる所の近くの道の高さとカーブ（カーテン）"></canvas>` +
    `<div class="replay-legend"><span class="key road"></span>道　<span class="key bridge"></span>橋・トンネル　色：横の揺れ <span class="key ramp"></span> 0 → ${A_MAX} m/s²</div>` +
    `<svg class="strip" viewBox="0 0 1000 110" preserveAspectRatio="none" role="img" aria-label="区間全体の高さ（上）と横の揺れ（下。上に出ると左カーブ）"></svg>` +
    `<div class="replay-ctrl"><button type="button" class="replay-play">▶ 再生</button><select class="replay-speed" aria-label="再生の速さ">${SPEEDS.map((x) => `<option value="${x}">${x} 倍速</option>`).join("")}</select><input class="replay-slider" type="range" min="0" step="10" value="0" aria-label="区間の中の位置" /></div>` +
    `<div class="replay-readout"></div>` +
    `<p class="replay-note"></p>`;
  dialog.querySelector("h3").textContent = title;
  document.body.append(dialog);
  openDialog = dialog;
  dialog.showModal();
  let raf = 0, closed = false;
  const ro = new ResizeObserver(() => { resize(); draw(); });
  dialog.addEventListener("close", () => {
    controller.abort();
    closed = true; // 予約済みの絵が残っていても、次の絵を予約しないように（読み込み中に閉じたときは playing はまだない）
    cancelAnimationFrame(raf);
    ro.disconnect();
    dialog.remove();
    if (openDialog === dialog) openDialog = null;
  });
  dialog.querySelector(".replay-close").addEventListener("click", () => dialog.close());
  const readout = dialog.querySelector(".replay-readout");
  const note = dialog.querySelector(".replay-note");
  readout.textContent = "読み込み中…";

  // 値（14_replay.py の書き出し。無ければ簡単な計算）
  let data = opts.values ? await packedValues(opts.values, controller.signal).catch(() => null) : null;
  if (controller.signal.aborted) return;
  if (!data) data = fallbackValues(feature, opts.limitAt ?? null);
  // その場で計算した区間（自分のルート）は、橋・トンネルの線（opts.structures）から、橋・トンネルの点を決める
  if (opts.structures && !data.s?.length) {
    data.s = structureRuns(data.lon, data.lat, await Promise.resolve(opts.structures).catch(() => []));
    if (controller.signal.aborted) return;
  }
  const { lon, lat, v, a } = data;
  const N = lon.length;
  const total = (N - 1) * STEP;
  const struct = new Uint8Array(N);
  for (const [s, e] of data.s) for (let i = s; i <= e; i++) struct[i] = 1;
  const xy = localXY(lon, lat);
  // 各点を通る時刻 [s]（10 m ÷ その区間の速さの足し合わせ）。仮定した速さで走ったときの時間
  const tcum = new Float64Array(N);
  for (let i = 1; i < N; i++) tcum[i] = tcum[i - 1] + STEP / Math.max((v[i - 1] + v[i]) / 2 / 3.6, 1);
  const tTotal = tcum[N - 1];
  const timeAt = (d) => {
    const f = Math.max(0, Math.min(N - 1, d / STEP)), i = Math.min(N - 2, Math.floor(f));
    return tcum[i] + (tcum[i + 1] - tcum[i]) * (f - i);
  };
  const posAt = (t) => {
    t = Math.max(0, Math.min(tTotal, t)); // 区間の外（始まりより前、終わりより後）にはしない
    let lo = 0, hi = N - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (tcum[mid] <= t) lo = mid; else hi = mid; }
    return (lo + Math.min(1, (t - tcum[lo]) / Math.max(tcum[hi] - tcum[lo], 1e-9))) * STEP;
  };
  const clock = (t) => `${Math.floor(t / 60)} 分 ${String(Math.floor(t % 60)).padStart(2, "0")} 秒`;
  // 高さの出典。高さを読む前（自分の道のページ。公開版にはない）は出さない
  note.hidden = opts.allowDem === false;
  note.innerHTML = `高さ：<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">地理院タイル</a>を加工`;

  // 状態
  const slider = dialog.querySelector(".replay-slider");
  slider.max = String(total);
  let pos = 0, playing = false, last = 0;
  let z = null, grade = null; // 高さが届くまでは null
  let view = "side", manual = null; // manual: ドラッグで決めた [向き, 傾き]
  let loadingText = "高さを読み込み中…";
  const canvas = dialog.querySelector(".curtain");
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  function resize() {
    const w = canvas.clientWidth || 900;
    canvas.width = Math.round(w * dpr);
    // 幅の狭い画面（スマホ）では、横長すぎると運転席の絵が見えにくいので、少し高くする
    canvas.height = Math.round(Math.min(380, Math.max(w * 0.45, Math.min(220, w * 0.7))) * dpr);
    canvas.style.height = `${canvas.height / dpr}px`;
  }

  // 見る向き。「横から」は、今いる所の前後の道の向きに直角に見る（進む向きが画面の右）
  function camera() {
    if (manual) return manual;
    const i = Math.round(pos / STEP);
    const p0 = xy[Math.max(0, i - 50)], p1 = xy[Math.min(N - 1, i + 100)];
    const yaw = -Math.atan2(p1[1] - p0[1], p1[0] - p0[0]);
    if (view === "top") return [yaw, 1.45];
    if (view === "oblique") return [yaw + 0.6, 0.75];
    return [yaw, 0.12];
  }

  // 運転席から見た絵（遠近あり）
  // 1. 酔わせない・嘘を描かない：向きは道に沿ってならした向きを、速さ×1.5 秒先へ向け、時間でもなめらかにする。
  //    手前を横切る道は欠けないよう近い面で切る。山の陰になる道（目から見上げる角度が、手前の道より低い所）は描かない。
  //    画角は横 約 70°。OS の「動きを減らす」設定のときは、向きの変化をさらにゆっくりにし、描く回数を減らす
  // 2. 手がかり：道の面は灰色、縁（路肩）を横の揺れで灰 → 紫、両脇に 20 m ごとの杭、前 400 m まで描いて奥をかすませる。
  //    1 車線が多い区間（one_lane_share 0.5 以上）は幅 4 m で中央線なし、ほかは 6.5 m
  // 3. 数字：次のカーブ（左右・半径・距離）、勾配の段階、速さ、横の揺れのメーター（直前 6 秒の履歴つき）
  const ONE_LANE = Number(p.one_lane_share ?? 0) >= 0.5;
  const ROAD_HALF = ONE_LANE ? 2 : 3.25, CURB = 0.6, EYE = 1.2, RANGE = 400, NEAR = 1, POST_EVERY = 2; // 杭は 2 点（20 m）ごと
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  // 点ごとの、ならした道の向き（前後 2 点の差を、さらに 40 m でならす）
  const tanX = new Float64Array(N), tanY = new Float64Array(N);
  {
    const hx = [], hy = [];
    for (let i = 0; i < N; i++) { const a0 = xy[Math.max(0, i - 2)], a1 = xy[Math.min(N - 1, i + 2)]; hx.push(a1[0] - a0[0]); hy.push(a1[1] - a0[1]); }
    const sx = smooth(hx, 40), sy = smooth(hy, 40);
    for (let i = 0; i < N; i++) { const l = Math.hypot(sx[i], sy[i]) || 1; tanX[i] = sx[i] / l; tanY[i] = sy[i] / l; }
  }
  const cam = { yaw: null, z: null, t: 0 };
  function drawDriver() {
    const W = canvas.width, H = canvas.height;
    const now = performance.now();
    if (reduced && playing && now - cam.t < 66) return; // 動きを減らす設定では、1 秒に 15 回まで
    const dt = cam.t ? Math.min(0.5, (now - cam.t) / 1000) : 1;
    cam.t = now;
    ctx.save();
    ctx.clearRect(0, 0, W, H);
    const zz = z ?? new Float64Array(N);
    const at = (f) => {
      const i = Math.max(0, Math.min(N - 2, Math.floor(f))), t = Math.max(0, Math.min(1, f - i));
      return [xy[i][0] + (xy[i + 1][0] - xy[i][0]) * t, xy[i][1] + (xy[i + 1][1] - xy[i][1]) * t, zz[i] + (zz[i + 1] - zz[i]) * t];
    };
    const tangent = (f) => { // 前後の点の向きを補間する（点をまたいでも道の縁がぴくぴくしない）
      const i = Math.max(0, Math.min(N - 2, Math.floor(f))), t = Math.max(0, Math.min(1, f - i));
      const x = tanX[i] + (tanX[i + 1] - tanX[i]) * t, y = tanY[i] + (tanY[i + 1] - tanY[i]) * t, l = Math.hypot(x, y) || 1;
      return [x / l, y / l];
    };
    const f0 = Math.min(N - 1.01, pos / STEP);
    const i0 = Math.round(f0);
    const [ex, ey, ez] = at(f0);
    // 向き：今いる所の道の向きを基本にし、速さ × 1 秒先（10〜40 m）の向きへ半分だけ、最大 25° まで振る。
    // （先の向きにそのまま向けると、急なカーブの手前で曲がった先を向き、目の前の道が画面の外に出てしまう）
    const look = Math.max(10, Math.min(40, v[i0] / 3.6)) / STEP;
    const [bx0, by0] = tangent(f0), [tx, ty] = tangent(Math.min(N - 1.01, f0 + look));
    const baseYaw = Math.atan2(by0, bx0);
    let turn = Math.atan2(ty, tx) - baseYaw;
    while (turn > Math.PI) turn -= 2 * Math.PI;
    while (turn < -Math.PI) turn += 2 * Math.PI;
    const target = baseYaw + Math.max(-0.44, Math.min(0.44, turn * 0.5));
    // 目の高さは、いつも今いる所の道に合わせる（遅れて追いつく形にすると、上り坂を倍速で再生したときに目が道より下に残り、
    // すぐ目の前の道が、奥の道を隠す「山」に見えて、道が消えるため）
    cam.z = ez;
    if (cam.yaw === null || !playing) { cam.yaw = target; } else {
      let d = target - cam.yaw;
      while (d > Math.PI) d -= 2 * Math.PI;
      while (d < -Math.PI) d += 2 * Math.PI;
      // ならす時間は、走っている時間（再生の倍速を掛けた時間）で決める。画面の時間で決めると、倍速が大きいときに急なカーブで大きく遅れる
      const k = 1 - Math.exp(-(dt * Number(speedSelect.value)) / (reduced ? 1.5 : 0.6));
      cam.yaw += d * k;
    }
    const fx = Math.cos(cam.yaw), fy = Math.sin(cam.yaw), rx = fy, ry = -fx; // 前と右
    const camZ = cam.z + EYE;
    const focal = Math.min(W, H * 1.8) * 0.7, horizon = H * 0.38; // 横の画角 約 70°
    const cam3 = (x, y, h) => { const dx = x - ex, dy = y - ey; return [dx * rx + dy * ry, dx * fx + dy * fy, h - camZ]; }; // [右, 前, 上]
    const screen = ([s, d, u]) => [W / 2 + (s / d) * focal, horizon - (u / d) * focal];
    // 近い面（前 NEAR m）で多角形を切る
    const clip = (poly) => {
      const out = [];
      for (let k = 0; k < poly.length; k++) {
        const A = poly[k], B = poly[(k + 1) % poly.length];
        const ina = A[1] >= NEAR, inb = B[1] >= NEAR;
        if (ina) out.push(A);
        if (ina !== inb) { const t = (NEAR - A[1]) / (B[1] - A[1]); out.push([A[0] + (B[0] - A[0]) * t, NEAR, A[2] + (B[2] - A[2]) * t]); }
      }
      return out.map(screen);
    };
    const fillPoly = (pts, color) => { if (pts.length < 3) return; ctx.fillStyle = color; ctx.beginPath(); pts.forEach(([x, y], k) => (k ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath(); ctx.fill(); };
    // 空と地面
    const sky = [233, 238, 244], ground = [228, 224, 212];
    ctx.fillStyle = `rgb(${sky})`; ctx.fillRect(-W, -H, 3 * W, H + horizon);
    ctx.fillStyle = `rgb(${ground})`; ctx.fillRect(-W, horizon, 3 * W, 2 * H);
    // 切れ目：運転席の 3 m 先から、10 m ごとの点、前 RANGE m まで
    const fEnd = Math.min(N - 1, f0 + RANGE / STEP);
    const cuts = [f0 + 0.3];
    for (let k = Math.floor(f0 + 0.3) + 1; k < fEnd; k++) cuts.push(k);
    cuts.push(fEnd);
    const slices = cuts.map((f) => {
      const [x, y, h] = at(f), [ux, uy] = tangent(f);
      const off = (k) => cam3(x + uy * k, y - ux * k, h); // k > 0 が右
      return { f, C: cam3(x, y, h), L: off(-ROAD_HALF), R: off(ROAD_HALF), LO: off(-ROAD_HALF - CURB), RO: off(ROAD_HALF + CURB) };
    });
    // 山の陰：目からより近く（奥行きが小さく）、画面の上で左右の位置が重なる道の方が、見上げる角度が大きければ隠れている。
    // 道に沿って先の所でも、急なカーブでは目に近くなることがあるので、道の順ではなく奥行きで比べる。
    // 目の前 OCCLUDER_M より近い道は、隠す側に使わない（標高のデータの細かいでこぼこで、目の前の道が奥の道をすべて隠してしまうため）
    const OCCLUDER_M = 15;
    const visible = slices.map((sl) => {
      const d = sl.C[1];
      if (d < NEAR) return true;
      const ang = sl.C[2] / d, x = sl.C[0] / d;
      const halfW = ROAD_HALF / d; // 道の半分の幅（画面の上の、奥行き 1 あたり）
      return !slices.some((o) => {
        const od = o.C[1];
        if (od < OCCLUDER_M || od >= d - 5) return false;
        return Math.abs(o.C[0] / od - x) < halfW + ROAD_HALF / od && o.C[2] / od > ang + 0.002;
      });
    });
    const mix3 = (c, q, t) => `rgb(${c.map((x, k) => Math.round(x + (q[k] - x) * t)).join(",")})`;
    const fogged = (rgb, d) => mix3(rgb, ground, Math.min(0.75, Math.max(0, (d - 60) / (RANGE - 60))));
    // 遠い所から順に描く（近い物が上に重なる）
    for (let k = slices.length - 2; k >= 0; k--) {
      if (!visible[k + 1]) continue;
      const A = slices[k], B = slices[k + 1];
      const i = Math.min(N - 1, Math.round(A.f)), d = Math.max(A.C[1], NEAR);
      const t = struct[i] ? 0 : Math.min(1, Math.abs(a[i]) / A_MAX);
      fillPoly(clip([A.LO, B.LO, B.RO, A.RO]), fogged(struct[i] ? [150, 150, 150] : [Math.round(200 + (92 - 200) * t), Math.round(200 + (52 - 200) * t), Math.round(205 + (140 - 205) * t)], d)); // 縁（路肩）
      fillPoly(clip([A.L, B.L, B.R, A.R]), fogged(struct[i] ? [140, 140, 140] : [118, 118, 122], d)); // 道の面
      if (!ONE_LANE && Math.floor(A.f) % 2 === 0) { // 中央の破線（10 m ごと）
        const w = 0.12;
        const cl = (S, sgn) => [S.C[0] + sgn * w, S.C[1], S.C[2] + 0.01];
        fillPoly(clip([cl(A, -1), cl(B, -1), cl(B, 1), cl(A, 1)]), fogged([245, 245, 245], d));
      }
      if (Math.round(A.f) % POST_EVERY === 0 && Number.isInteger(A.f)) { // 杭（高さ 1 m、道の縁の 1.5 m 外）
        for (const sgn of [-1, 1]) {
          const base = sgn < 0 ? A.LO : A.RO;
          const out = [base[0] + sgn * 0.9, base[1], base[2]];
          if (out[1] < NEAR) continue;
          const [px, py] = screen(out), [qx, qy] = screen([out[0], out[1], out[2] + 1]);
          ctx.strokeStyle = fogged([255, 255, 255], d); ctx.lineWidth = Math.max(1, (0.12 / out[1]) * focal);
          ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(qx, qy); ctx.stroke();
          ctx.fillStyle = fogged(t > 0.5 ? [92, 52, 140] : [60, 60, 60], d); // 頭の反射板（横の揺れが大きい所は紫）
          ctx.fillRect(qx - ctx.lineWidth, qy, ctx.lineWidth * 2, Math.max(2, (0.18 / out[1]) * focal));
        }
      }
    }
    ctx.restore();
    // 数字
    // 絵の幅が狭いとき（スマホ）は、文字とメーターを小さくする（そのままだと、絵のほとんどを覆うため）
    const narrow = W / dpr < 480;
    const pad = (narrow ? 6 : 10) * dpr, fs = (narrow ? 11 : 13) * dpr;
    ctx.font = `${fs}px sans-serif`;
    const box = (x, y, lines, align = "left") => {
      const w = Math.max(...lines.map((l) => ctx.measureText(l).width)) + pad * 2, h = lines.length * fs * 1.45 + pad;
      const bx = align === "right" ? x - w : x;
      ctx.fillStyle = "rgba(255,255,255,.85)"; ctx.fillRect(bx, y, w, h);
      ctx.fillStyle = "#222";
      lines.forEach((l, k) => ctx.fillText(l, bx + pad, y + pad + fs * (k + 0.9)));
      return h;
    };
    // 次のカーブ（横の揺れ 1.5 m/s² 以上が続く所）
    let curveText = null; // 前 400 m にきついカーブがなければ、何も出さない
    const inCurve = Math.abs(a[i0]) >= 1.5;
    for (let i = i0 + (inCurve ? 0 : 1); i < Math.min(N, i0 + RANGE / STEP); i++) {
      if (Math.abs(a[i]) < 1.5) continue;
      let j = i, best = i;
      while (j < N && Math.abs(a[j]) >= 1.5 && Math.sign(a[j]) === Math.sign(a[i])) { if (Math.abs(a[j]) > Math.abs(a[best])) best = j; j++; }
      const r = (v[best] / 3.6) ** 2 / Math.abs(a[best]);
      const dist = (i - i0) * STEP;
      const shape = `${a[i] > 0 ? "◀ 左" : "▶ 右"}・半径 約 ${Math.round(r / 5) * 5} m`; // 下の「カーブ」の枠と同じ書き方
      curveText = dist <= 0 ? `カーブの中　${shape}` : `次のカーブ　${shape}　${dist} m 先`;
      break;
    }
    const curveW = curveText ? ctx.measureText(curveText).width + pad * 2 : 0;
    const gtext = grade ? (struct[i0] ? "橋・トンネル" : gradeWord(grade[i0])) : opts.allowDem === false && z && !z.some((h) => h) ? "勾配：高さを読んでいません" : "勾配：読み込み中";
    const leftH = box(pad, pad, [`速さ ${Math.round(v[i0])} km/h`, gtext]);
    if (curveText) {
      // 左上の箱と横に並ばないときは、その下に出す
      const leftW = Math.max(ctx.measureText(`速さ ${Math.round(v[i0])} km/h`).width, ctx.measureText(gtext).width) + pad * 2;
      box(W - pad, leftW + curveW + pad * 3 > W ? pad * 2 + leftH : pad, [curveText], "right");
    }
    // 横の揺れのメーター（直前 6 秒の履歴。上が左に振られる側）
    const mw = Math.min(200, (W / dpr) * 0.38) * dpr, mh = (narrow ? 36 : 60) * dpr, mx = W - mw - pad, my = H - mh - pad - 18 * dpr;
    ctx.fillStyle = "rgba(255,255,255,.85)"; ctx.fillRect(mx, my - 18 * dpr, mw, mh + 18 * dpr);
    ctx.strokeStyle = "#bbb"; ctx.lineWidth = dpr; ctx.beginPath(); ctx.moveTo(mx, my + mh / 2); ctx.lineTo(mx + mw, my + mh / 2); ctx.stroke();
    const tNow = timeAt(pos);
    ctx.strokeStyle = "#5c348c"; ctx.lineWidth = 2 * dpr; ctx.beginPath();
    for (let q = 0; q <= 60; q++) {
      const tt = tNow - 6 + q * 0.1;
      const ii = tt < 0 ? 0 : Math.min(N - 1, Math.round(posAt(tt) / STEP));
      const yy = my + mh / 2 - (Math.max(-A_MAX, Math.min(A_MAX, a[ii])) / A_MAX) * (mh / 2 - 2);
      q ? ctx.lineTo(mx + (q / 60) * mw, yy) : ctx.moveTo(mx, yy);
    }
    ctx.stroke();
    ctx.fillStyle = "#222"; ctx.font = `${(narrow ? 10 : 12) * dpr}px sans-serif`;
    ctx.fillText(`横の揺れ ${Math.abs(a[i0]).toFixed(1)} m/s²`, mx + 6 * dpr, my - 5 * dpr);
    if (!z) { ctx.fillStyle = "#666"; ctx.fillText(loadingText, pad, 70 * dpr); }
  }

  function draw() {
    const W = canvas.width, H = canvas.height;
    if (!W) return;
    if (view === "driver") { drawDriver(); return; }
    ctx.clearRect(0, 0, W, H);
    const i0 = Math.max(0, Math.round((pos - BACK) / STEP)), i1 = Math.min(N - 1, Math.round((pos + AHEAD) / STEP));
    const ic = Math.min(N - 1, Math.round(pos / STEP));
    const zz = z ?? new Float64Array(N);
    let lo = Infinity, hi = -Infinity;
    for (let i = i0; i <= i1; i++) { lo = Math.min(lo, zz[i]); hi = Math.max(hi, zz[i]); }
    const base = lo - 20;
    const [yaw, pitch] = camera();
    const [ox, oy] = xy[ic];
    const span = BACK + AHEAD;
    // 縮尺のない座標（横 u、縦 t）。高さも横と同じ縮尺（強調しない）
    const raw = (i, h) => {
      const dx = xy[i][0] - ox, dy = xy[i][1] - oy;
      const u = dx * Math.cos(yaw) - dy * Math.sin(yaw), w = dx * Math.sin(yaw) + dy * Math.cos(yaw);
      return [u, w * Math.sin(pitch) + (h - zz[ic]) * Math.cos(pitch)];
    };
    // 描く範囲が画面に収まるよう、縮尺と上下の位置を決める（横は前後の距離で決め、はみ出すときは小さくする）
    let tMin = Infinity, tMax = -Infinity, uMin = Infinity, uMax = -Infinity;
    for (let i = i0; i <= i1; i++) for (const h of [base, zz[i]]) { const [u, t] = raw(i, h); tMin = Math.min(tMin, t); tMax = Math.max(tMax, t); uMin = Math.min(uMin, u); uMax = Math.max(uMax, u); }
    const scale = Math.min((W * 0.86) / span, (H * 0.84) / Math.max(tMax - tMin, 1), (W * 0.9) / Math.max(uMax - uMin, 1));
    const midT = (tMin + tMax) / 2, midU = (uMin + uMax) / 2;
    const proj = (i, h) => {
      const [u, t] = raw(i, h);
      return [W / 2 + (u - midU) * scale, H / 2 - (t - midT) * scale];
    };
    // 地面（いちばん低い所）の線
    ctx.lineWidth = dpr;
    ctx.strokeStyle = "rgba(120,110,90,.6)";
    ctx.beginPath();
    for (let i = i0; i <= i1; i++) { const [x, y] = proj(i, base); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.stroke();
    // 幕の面（横の揺れで塗る）
    for (let i = i0; i < i1; i++) {
      const [ax, ay] = proj(i, base), [bx, by] = proj(i + 1, base), [cx, cy] = proj(i + 1, zz[i + 1]), [dx, dy] = proj(i, zz[i]);
      ctx.fillStyle = curveColor(a[i]);
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.lineTo(cx, cy); ctx.lineTo(dx, dy); ctx.closePath(); ctx.fill();
    }
    // 高さの目盛り（50 m ごとの横線）
    if (z) {
      ctx.strokeStyle = "rgba(255,255,255,.6)";
      ctx.lineWidth = dpr;
      for (let L = Math.ceil(base / 50) * 50; L <= hi; L += 50) {
        ctx.beginPath();
        let on = false;
        for (let i = i0; i <= i1; i++) {
          if (zz[i] < L) { on = false; continue; }
          const [x, y] = proj(i, L);
          on ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
          on = true;
        }
        ctx.stroke();
      }
    }
    // 道（上の縁）。白い縁取りのあと、橋・トンネルは破線
    const edge = (color, width, dash, pick) => {
      ctx.strokeStyle = color; ctx.lineWidth = width * dpr; ctx.setLineDash(dash.map((d) => d * dpr));
      ctx.beginPath();
      let on = false;
      for (let i = i0; i <= i1; i++) {
        if (!pick(i)) { on = false; continue; }
        const [x, y] = proj(i, zz[i]);
        on ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        on = true;
      }
      ctx.stroke();
      ctx.setLineDash([]);
    };
    edge("#fff", 6, [], () => true);
    edge("#3a2f25", 3, [], (i) => !struct[i]);
    edge("#3a2f25", 3, [6, 5], (i) => struct[i]);
    // 今の位置
    const [cx, cy] = proj(ic, zz[ic]), [bx, by] = proj(ic, base);
    ctx.strokeStyle = "#1f4fd1"; ctx.lineWidth = 2 * dpr;
    ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(cx, cy); ctx.stroke();
    ctx.fillStyle = "#1f4fd1"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 2 * dpr;
    ctx.beginPath(); ctx.arc(cx, cy, 7 * dpr, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
    if (!z) { ctx.fillStyle = "#666"; ctx.font = `${13 * dpr}px sans-serif`; ctx.fillText(loadingText, 12 * dpr, 22 * dpr); }
  }
  resize();
  ro.observe(canvas);

  // 下の帯：区間全体の高さ（上）と横の揺れ（下）。押す・なぞると、その位置へ
  const strip = dialog.querySelector(".strip");
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const [k, val] of Object.entries(attrs)) e.setAttribute(k, val); return e; };
  const X = (i) => (i / Math.max(N - 1, 1)) * 1000;
  const every = Math.max(1, Math.round(N / 1000));
  const accel = [];
  for (let i = 0; i < N; i += every) accel.push(`${X(i).toFixed(1)},${(85 - (Math.max(-A_MAX, Math.min(A_MAX, a[i])) / A_MAX) * 22).toFixed(1)}`);
  strip.append(
    el("line", { x1: 0, x2: 1000, y1: 85, y2: 85, stroke: "#bbb", "vector-effect": "non-scaling-stroke" }),
    el("polyline", { points: accel.join(" "), fill: "none", stroke: "#5c348c", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }),
  );
  const windowBand = el("rect", { y: 0, height: 110, fill: "rgba(31,79,209,.10)" });
  const cursor = el("line", { y1: 0, y2: 110, stroke: "#1f4fd1", "stroke-width": 2, "vector-effect": "non-scaling-stroke" });
  strip.append(windowBand, cursor);
  function drawStripProfile() {
    const zlo = minOf(z), zhi = maxOf(z);
    const Y = (h) => 58 - ((h - zlo) / Math.max(zhi - zlo, 1)) * 52;
    const pts = [];
    for (let i = 0; i < N; i += every) pts.push(`${X(i).toFixed(1)},${Y(z[i]).toFixed(1)}`);
    strip.insertBefore(el("polygon", { points: `0,60 ${pts.join(" ")} 1000,60`, fill: "#d9d2c3", stroke: "#8a7a5a", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }), strip.firstChild);
    strip.setAttribute("aria-label", `区間全体の高さ（上。${Math.round(zlo)}〜${Math.round(zhi)} m）と横の揺れ（下。上に出ると左カーブ）`);
  }
  const seek = (e) => {
    const r = strip.getBoundingClientRect();
    pos = Math.max(0, Math.min(total, ((e.clientX - r.left) / r.width) * total));
    update();
  };
  let seeking = false;
  strip.addEventListener("pointerdown", (e) => { seeking = true; strip.setPointerCapture(e.pointerId); seek(e); });
  strip.addEventListener("pointermove", (e) => { if (seeking) seek(e); });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) strip.addEventListener(type, () => { seeking = false; });

  // 見る向き（ボタン）と、ドラッグで回す
  for (const b of dialog.querySelectorAll(".replay-views button")) {
    b.addEventListener("click", () => {
      view = b.dataset.view;
      manual = null;
      for (const o of dialog.querySelectorAll(".replay-views button")) o.setAttribute("aria-pressed", String(o === b));
      // 運転席ではカーテンが出ないので、その説明を消す（並びが動かないよう、場所は残す）
      dialog.querySelector(".replay-legend").style.visibility = view === "driver" ? "hidden" : "";
      cam.yaw = null;
      draw();
    });
  }
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => { if (view === "driver") return; drag = [e.clientX, e.clientY, ...camera()]; canvas.setPointerCapture(e.pointerId); }); // 運転席では回さない
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    manual = [drag[2] + (e.clientX - drag[0]) * 0.01, Math.max(0.05, Math.min(1.5, drag[3] + (e.clientY - drag[1]) * 0.01))];
    draw();
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(type, () => { drag = null; });

  function update() {
    slider.value = String(Math.round(pos / STEP) * STEP);
    const i = Math.min(N - 1, Math.round(pos / STEP));
    const ai = a[i], vi = v[i];
    const r = Math.abs(ai) > 0.02 ? (vi / 3.6) ** 2 / Math.abs(ai) : Infinity;
    const curve = r > 1000 ? "ほぼまっすぐ" : `${ai > 0 ? "左" : "右"}・半径 約 ${Math.round(r / 5) * 5} m`;
    // 今いる所の様子は、見出しの付いた枠に分けて出す（坂と標高は、高さを読んでから）
    const items = [["カーブ", curve], ["横の揺れ", `${Math.abs(ai).toFixed(1)} m/s²`], ["速さ", `${Math.round(vi)} km/h`]];
    if (grade) items.push(["坂", struct[i] ? "橋・トンネル" : gradeWord(grade[i])], ["標高", `${Math.round(z[i])} m`]);
    const progress = `${(pos / 1000).toFixed(2)} / ${(total / 1000).toFixed(2)} km　${clock(timeAt(pos))} / ${clock(tTotal)}`;
    if (readout.dataset.items !== String(items.length)) {
      readout.innerHTML = `<p class="replay-progress"></p><dl class="replay-now">${items.map(() => "<div><dt></dt><dd></dd></div>").join("")}</dl>`;
      readout.dataset.items = String(items.length);
    }
    readout.querySelector(".replay-progress").textContent = progress;
    readout.querySelectorAll(".replay-now > div").forEach((cell, k) => { cell.firstChild.textContent = items[k][0]; cell.lastChild.textContent = items[k][1]; });
    slider.setAttribute("aria-valuetext", `${progress}　${items.map(([label, value]) => `${label} ${value}`).join("　")}`);
    const x = X(i);
    cursor.setAttribute("x1", x); cursor.setAttribute("x2", x);
    const wb = X(Math.max(0, i - BACK / STEP)), we = X(Math.min(N - 1, i + AHEAD / STEP));
    windowBand.setAttribute("x", wb); windowBand.setAttribute("width", Math.max(0, we - wb));
    draw();
  }
  slider.addEventListener("input", () => { pos = Number(slider.value); update(); });
  const play = dialog.querySelector(".replay-play");
  // 再生は時間で進める：時計の時間 × 倍速だけ走った所に印を置く（遅い所はゆっくり、速い所はさっと進む）
  const speedSelect = dialog.querySelector(".replay-speed");
  speedSelect.value = String(SPEEDS.find((x) => tTotal / x <= TARGET_SECONDS) ?? SPEEDS[SPEEDS.length - 1]);
  function frame(now) {
    if (!playing || closed) return;
    // 経った時間は 0 より小さくしない。requestAnimationFrame の時刻（now）はその絵の始まりの時刻なので、
    // 再生を押した時刻（last）より少し前になることがある。そのままだと位置が区間の始まりより前になり、描けずに止まっていた（画面が灰色のまま）
    pos = posAt(timeAt(pos) + (Math.max(0, now - last) / 1000) * Number(speedSelect.value));
    last = now;
    update();
    if (pos >= total) { playing = false; play.textContent = "▶ 再生"; draw(); return; }
    raf = requestAnimationFrame(frame);
  }
  play.addEventListener("click", () => {
    // 予約済みの絵を取り消してから切り替える（止めてすぐ押し直すと、前の予約が生きていて、再生の繰り返しが 2 本になるため）
    cancelAnimationFrame(raf);
    playing = !playing;
    play.textContent = playing ? "■ 止める" : "▶ 再生";
    if (!playing) draw(); // 止めたら、遅れのない向きで描き直す
    if (playing) { if (pos >= total) pos = 0; manual = null; last = performance.now(); raf = requestAnimationFrame(frame); }
  });
  update();

  // 高さを自動では読まないとき（自分の道のページ。公開版にはない）：高さは平らにしてカーブだけを見せ、押したときだけ地理院から読む
  if (opts.allowDem === false) {
    z = new Array(N).fill(0);
    const ask = document.createElement("p");
    ask.className = "replay-note";
    ask.innerHTML = `高さを読むと、国土地理院におおよその場所が伝わります。 <button type="button" class="replay-dem">高さを読む</button>`;
    note.after(ask);
    ask.querySelector("button").addEventListener("click", () => { ask.remove(); note.hidden = false; z = null; loadingText = "高さを読み込み中…"; draw(); readHeights(); });
    update();
    return;
  }
  readHeights();

  // 高さ（まとめて読む。閉じたら止める。読めなかったタイルの所と、橋・トンネルは前後でつなぐ）
  async function readHeights() {
  try {
    const res = await loadHeights(lon, lat, controller.signal, (d, n) => { loadingText = `高さを読み込み中…（標高タイル ${d} / ${n} 枚）`; if (!z) draw(); });
    const raw = fillGaps(res.z.map((h, i) => (struct[i] ? NaN : h)));
    z = smooth(raw, 200);
    const g0 = z.map((h, i) => (i === 0 ? 0 : ((h - z[i - 1]) / STEP) * 100));
    g0[0] = g0[1] ?? 0;
    grade = smooth(g0, 200);
    if (res.failed) note.append(`（${res.total} 枚のうち ${res.failed} 枚を読めませんでした）`);
    drawStripProfile();
    update();
  } catch (e) {
    if (!controller.signal.aborted) { loadingText = "高さを読み込めませんでした。窓を開き直してください。"; draw(); }
  }
  }
}
