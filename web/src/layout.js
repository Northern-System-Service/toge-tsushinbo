// 画面の並び：左の列の幅を変えるつまみと、地図の上の詳細のカードを動かす仕組み。
const $ = (id) => document.getElementById(id);
// スマホの幅か（style.css の @media (max-width: 700px) と同じ境目）
export const isPhone = () => matchMedia("(max-width: 700px)").matches;
let getMap = () => null;
// ブラウザの保存の機能（localStorage）。サイトのデータの保存を禁止した設定などでは使うと例外になるので、そのときは覚えずに進める
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* 覚えられなくても、そのまま進める */ } },
  remove: (k) => { try { localStorage.removeItem(k); } catch { /* 同上 */ } },
};
export function setupLayout(mapGetter) {
  getMap = mapGetter;
  setupResizer();
  setupDetailDrag();
  // 出典が出たとき、出典の「i」を押したとき、画面の幅が変わったときに、カードの下の空きを合わせる
  new MutationObserver(fitAboveCredit).observe($("map"), { childList: true, subtree: true });
  $("map").addEventListener("click", () => requestAnimationFrame(fitAboveCredit));
  window.addEventListener("resize", fitAboveCredit);
}

// 地図の出典が 2 行以上になっても、詳細のカードで隠れないように、出典の高さだけカードを上げる（style.css の --credit）
function fitAboveCredit() {
  const credit = document.querySelector("#map .maplibregl-ctrl-attrib");
  $("stage").style.setProperty("--credit", `${credit?.offsetHeight ?? 24}px`);
}

// 左の列の幅。列と地図の境目をドラッグして変える。幅はブラウザーに覚えておく
const SIDEBAR_KEY = "sick-roads:sidebar";
const SIDEBAR_MIN = 240;
function setSidebarWidth(px) {
  const width = Math.round(Math.min(Math.max(px, SIDEBAR_MIN), window.innerWidth * 0.6));
  document.documentElement.style.setProperty("--sidebar", `${width}px`);
  getMap()?.resize();
  return width;
}
function setupResizer() {
  const handle = $("resizer");
  const saved = Number(store.get(SIDEBAR_KEY));
  if (saved >= SIDEBAR_MIN) setSidebarWidth(saved);
  const save = (width) => store.set(SIDEBAR_KEY, String(width));
  handle.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    try {
      handle.setPointerCapture(event.pointerId); // 指やカーソルが外に出ても、動きを受け取る
    } catch {
      // 受け取れない環境では、そのまま続ける
    }
    handle.classList.add("dragging");
    document.body.classList.add("resizing");
    let width = null;
    const move = (e) => (width = setSidebarWidth(e.clientX));
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.classList.remove("dragging");
      document.body.classList.remove("resizing");
      if (width != null) save(width);
      keepDetailInside();
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up, { once: true });
    handle.addEventListener("pointercancel", up, { once: true });
  });
  // ダブルクリックで、もとの幅に戻す
  handle.addEventListener("dblclick", () => {
    document.documentElement.style.removeProperty("--sidebar");
    store.remove(SIDEBAR_KEY);
    getMap()?.resize();
    keepDetailInside();
  });
  // キーボードでも変えられるようにする
  handle.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    save(setSidebarWidth($("sidebar").getBoundingClientRect().width + (event.key === "ArrowRight" ? 20 : -20)));
  });
}

// 詳細のカードの位置。上の部分（順位と名前）をつかんで動かす。動かした位置は、閉じるまで保つ
let detailOffset = { x: 0, y: 0 };
function applyDetailOffset() {
  $("detail").style.transform = detailOffset.x || detailOffset.y ? `translate(${detailOffset.x}px, ${detailOffset.y}px)` : "";
}
// カードが地図の外に出ないように、位置を直す
export function keepDetailInside() {
  const card = $("detail");
  if (card.hidden) return;
  const stage = $("stage").getBoundingClientRect();
  const rect = card.getBoundingClientRect();
  const margin = 8;
  let dx = 0;
  let dy = 0;
  if (rect.left < stage.left + margin) dx = stage.left + margin - rect.left;
  else if (rect.right > stage.right - margin) dx = Math.max(stage.right - margin - rect.right, stage.left + margin - rect.left);
  if (rect.top < stage.top + margin) dy = stage.top + margin - rect.top;
  else if (rect.bottom > stage.bottom - margin) dy = Math.max(stage.bottom - margin - rect.bottom, stage.top + margin - rect.top);
  if (dx || dy) {
    detailOffset = { x: detailOffset.x + dx, y: detailOffset.y + dy };
    applyDetailOffset();
  }
}
function setupDetailDrag() {
  const card = $("detail");
  card.addEventListener("pointerdown", (event) => {
    // つかめるのは上の部分だけ。リンクやボタンは、そのまま押せる。スマホの幅では、カードは下に固定するので動かさない
    if (isPhone() || !event.target.closest(".top") || event.target.closest("a, button")) return;
    event.preventDefault();
    try {
      card.setPointerCapture(event.pointerId); // 指やカーソルが外に出ても、動きを受け取る
    } catch {
      // 受け取れない環境では、そのまま続ける
    }
    document.body.classList.add("moving");
    const start = { x: event.clientX - detailOffset.x, y: event.clientY - detailOffset.y };
    const move = (e) => {
      detailOffset = { x: e.clientX - start.x, y: e.clientY - start.y };
      applyDetailOffset();
    };
    const up = () => {
      card.removeEventListener("pointermove", move);
      document.body.classList.remove("moving");
      keepDetailInside();
    };
    card.addEventListener("pointermove", move);
    card.addEventListener("pointerup", up, { once: true });
    card.addEventListener("pointercancel", up, { once: true });
  });
  // ダブルクリックで、もとの位置に戻す
  card.addEventListener("dblclick", (event) => {
    if (!event.target.closest(".top")) return;
    detailOffset = { x: 0, y: 0 };
    applyDetailOffset();
  });
  window.addEventListener("resize", keepDetailInside);
}

// 選んだ区間を地図に収めるときに、下に空ける高さ（カードの高さ ＋ 下の出典 ＋ 余白）。低い画面では、地図が残るように抑える
export function cardSpace() {
  const stage = $("stage"), credit = parseFloat(stage.style.getPropertyValue("--credit")) || 24;
  return Math.max(60, Math.min($("detail").offsetHeight + credit + 30, stage.clientHeight - 70 - 120));
}
