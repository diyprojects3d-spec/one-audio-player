"use strict";
/* ============================================================ basics */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const api = (p) => fetch(p, { cache: "no-store" }).then((r) => r.json().then((j) => { if (!r.ok) throw new Error(j.error || r.status); return j; }));
const post = (p, body) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })
  .then((r) => r.json().then((j) => { if (!r.ok) throw new Error(j.error || r.status); savedHint(p); return j; }));
/* a small "✓ Saved" next to the settings title after a change – the page stays where it is */
const SAVE_URLS = /^api\/(config|audio|light|oled|encoder|display|services|weather|fan|name|lang|clock|vu|eq)/;
let savedT = 0;
function savedHint(p) {
  try {
    if (typeof settingsOpen === "undefined" || !settingsOpen || !SAVE_URLS.test(p)) return;
    let el = document.getElementById("s-saved");
    if (!el) { el = document.createElement("span"); el.id = "s-saved"; el.className = "s-saved"; document.querySelector("#settings .s-head").appendChild(el); }
    el.textContent = "✓ " + (typeof t === "function" ? t("Saved") : "Saved");
    el.classList.add("on"); clearTimeout(savedT); savedT = setTimeout(() => el.classList.remove("on"), 1600);
  } catch (_) {}
}
const fmtT = (t) => { t = Math.max(0, Math.floor(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = String(t % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`; };
const KIOSK = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname) || /[?&]kiosk/.test(location.search);
if (KIOSK) {
  document.documentElement.classList.add("KI");
  /* the little "playing" bars dance to the music (spectrum from the player) – CSS fallback when it can't be measured */
  const BEAT = { es: null, v: [0.2, 0.2, 0.2, 0.2, 0.2], last: 0 };
  const beatBars = () => [...document.querySelectorAll(".eq")].filter((e) => e.offsetParent !== null && !e.closest(".paused"));
  setInterval(() => {
    document.querySelectorAll(".paused .eq i").forEach((i) => (i.style.transform = ""));
    const want = !document.hidden && typeof S !== "undefined" && S.state === "play" && beatBars().length > 0;
    if (want && !BEAT.es) {
      try {
        BEAT.es = new EventSource("api/vu?m=spectrum");
        BEAT.es.onmessage = (e) => {
          const d = JSON.parse(e.data), h = document.documentElement;
          if (!d.sp) { h.classList.remove("eq-live"); return; }
          const sp = d.sp, avg = (a, b) => sp.slice(a, b).reduce((x, y) => x + y, 0) / (b - a);
          const t = [avg(0, 2), avg(2, 5), avg(5, 9), avg(9, 12), avg(12, 16)];
          for (let k = 0; k < 5; k++) {                          // quick up, gentle down; loud parts reach ~85 %, not the top every time
            const tg = Math.max(.12, Math.min(.88, (t[k] - .32) * 1.35));
            BEAT.v[k] = tg > BEAT.v[k] ? BEAT.v[k] * .35 + tg * .65 : BEAT.v[k] * .8 + tg * .2;
          }
          h.classList.add("eq-live");
          beatBars().forEach((bx) => [...bx.children].forEach((i, k) => { i.style.transform = `scaleY(${BEAT.v[k % 5].toFixed(3)})`; }));
        };
      } catch (_) { BEAT.es = null; }
    } else if (!want && BEAT.es) {
      BEAT.es.close(); BEAT.es = null; document.documentElement.classList.remove("eq-live");
    }
  }, 1000);
}     // on the Pi itself: skip live blur effects (they cost every frame)
let toastT;
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 3200); }
function paintIcons(root = document) { $$("i[data-ic]", root).forEach((el) => { el.outerHTML = ic(el.dataset.ic, el.className); }); }
$("#wdefs").innerHTML = WDEFS;
paintIcons();
if (KIOSK) document.documentElement.classList.add("kiosk");

let CFG = { device_name: "", display: { layout: "auto", rotation: 0, text: "normal" }, clock: { enabled: true, idle_seconds: 120, clock_24h: true }, weather: {}, services: {} };
let BOOT_VERSION = null, INFO = {}, S = { source: null, state: "stop" }, recvAt = Date.now();

/* ============================================================ layout */
function applyLayout() {
  const html = document.documentElement, d = CFG.display || {};
  const rot = Number(d.rotation) || 0;
  let w = innerWidth, h = innerHeight;
  if (rot === 90 || rot === 270) [w, h] = [h, w];
  const r = w / h;
  let L = d.layout && d.layout !== "auto" ? d.layout : r >= 2.15 ? "ultra" : r >= 1.25 ? "wide" : r >= 0.8 ? "square" : "portrait";
  let bg = "black";   // no background choice for now – only two looks, Dark (black) and Light
  if (themeNow() === "light") bg = "light";     // light mode (Settings → Display → Appearance), like a phone in light mode
  html.className = html.className.replace(/\b(L|R|T|TH|BG)-\S+/g, "").trim();
  html.classList.add("L-" + L, "R-" + rot, "T-" + (d.text === "large" ? "large" : "normal"), "TH-" + (bg === "light" || bg === "champagne" ? "light" : "dark"), "BG-" + bg);
  html.classList.add("HS-icons");        // only the big icons: the widget home screen is gone
  html.style.background = "";           // the black placeholder from index.html (no colour flash while starting)
  html.classList.toggle("ANIM", d.anim !== false);
  html.classList.add("LOGO");                                      // the "one" logo is always shown
  PL_LOOKS.forEach((k) => html.classList.toggle("PL-" + k, plLook() === k));
  html.classList.remove("AMB-soft");
  html.classList.remove("AMB-full");   // always the classic glow from the cover edge (the "Full cover" look covers the whole-screen variant)
  try { specSync(); } catch (_) {}
  // only two icon styles now: iOS (colour tiles) and iOS dark (see-through dark tiles, coloured symbols)
  ["glass", "rich", "flat"].forEach((k) => html.classList.remove("IS-" + k));
  html.classList.add("IS-ios", "IS-ioscol");
  html.classList.remove("IS-iosd");
  // only the cards, in eight colours and three shapes; the older icon styles are gone (they become "colour")
  html.classList.add("IS-cards");
  ihCards();
  const tc = $("#theme-color"); if (tc) tc.content = bg === "light" ? "#a3a3a1" : "#0b0b0c";
  if (KIOSK) html.classList.add("kiosk");
  if (libOpen) html.classList.add("lib-open");
  applyPicture();
  lastTitleKey = "";
  renderPlayer();
  if (window.applyGridSoon) window.applyGridSoon();
}
addEventListener("resize", applyLayout);
addEventListener("resize", () => { if (settingsOpen) try { renderSideNav(); } catch (_) {} });
function themeNow() {
  const t = (CFG.display || {}).theme || "dark";
  return t === "light" ? "light" : "dark";   // only Dark and Light (an old "auto" → Dark)
}
let lastTheme = null;
setInterval(() => { const t = themeNow(); if (lastTheme && t !== lastTheme) applyLayout(); lastTheme = t; }, 60000);

/* ============================================================ which screen */
let screen = null, settingsOpen = false, libOpen = false, setupForced = false, homeForced = true, playKey = "", bigPending = false, stateSeen = false;  // always start on the home screen
/* pages that come from an add-on (server/addons.py). Each has: key, title, icon, sub, page(view) = one of its album-like
   pages, mine(player state, opened from), back(state), tile(view), click(event), render(list, api), leave(list), settings(body) */
const PLUG = [], plugOf = (k) => PLUG.find((p) => p.key === k);
let LASTP = null;   // the last song on the player (where it came from), kept after the list ends
function route() {
  const needSetup = setupForced || CFG.wizard_done === false || (INFO.wifi && !INFO.wifi.connected && INFO.wifi.radio !== false && !CFG.setup_done);
  let want = needSetup ? "setup" : S.source && !homeForced ? "player" : "home";
  if (S.source && S.file) LASTP = { source: S.source, from: S.from, file: S.file, album: S.album, artist: S.artist, pctx: S.pctx, station: S.station };
  // the list played to its end (nobody pressed home) – back to the album / TIDAL list / stations it came from
  const ended = screen === "player" && want === "home" && !homeForced && !needSetup && LASTP && !settingsOpen;
  if (want !== screen) {
    screen = want;
    document.documentElement.dataset.screen = want;
    for (const id of ["setup", "home", "player"]) $("#" + id).hidden = id !== want;
    if (want === "setup") { wz = CFG.wizard_done === false && !setupForced; setupShow(wz ? "lang" : "list"); }
    if (want !== "player") showVol(false);
    if (ended) setTimeout(() => { if (screen === "home" && !S.source) $("#p-back").click(); }, 50);
  }
  $("#settings").hidden = !settingsOpen;
  lightView();
}
/* undervoltage warning (Settings → Display): nothing on screen while the supply is fine */
let _pwrWarnT = 0;
async function powerTick() {
  let el = $("#pwr");
  if ((CFG.display || {}).pwr_warn === false) { if (el) el.remove(); return; }
  let p; try { p = await api("api/power"); } catch (_) { return; }
  if (!(p.uv_now || (p.v != null && p.v < 4.85))) { if (el) el.remove(); return; }
  const v = p.v == null ? "" : p.v.toFixed(2).replace(".", (CFG.language || "en") === "en" ? "." : ",") + " V";     // only a Pi 5 can measure it
  if (!el) { el = document.createElement("div"); el.id = "pwr"; document.body.appendChild(el); }
  el.className = "low";
  el.textContent = "⚠ " + (v || t("Undervoltage!"));
  if (Date.now() - _pwrWarnT > 120000) { _pwrWarnT = Date.now(); toast((t("Undervoltage!") + " " + v).trim()); }
}
setInterval(() => { try { if (CFG && CFG.display) powerTick(); } catch (_) {} }, 4000);
let _lv = null;
function lightView() {                    // ambilight: cover colour only while the big player is on screen
  if (!KIOSK) return;
  const on = screen === "player" && !settingsOpen && !(libOpen && document.documentElement.classList.contains("lib-full"));
  // while the VU meters are on screen the strip takes the meters' colour
  const vu = (typeof VU !== "undefined" && VU.on) ? (VU_LIGHT[vuStyle()] || "#ff8a2a") : null;
  const key = on + "|" + vu;
  if (key === _lv) return;
  _lv = key;
  post("api/light/view", { player: on, vu }).catch(() => { _lv = null; });
}
if (KIOSK) setInterval(() => { try { lightView(); } catch (_) {} }, 1000);

/* ============================================================ live state */
// the "Reconnecting…" notice only after 5 s without a connection (a phone drops the live link every time
// the screen locks or Safari goes to the background – that short gap is not worth a notice); back in front → reconnect at once
let ES = null, offT = 0, retryT = 0;
const offShow = (on) => { clearTimeout(offT); if (!on) return $("#offline").classList.remove("on"); offT = setTimeout(() => { if (!document.hidden) $("#offline").classList.add("on"); }, 5000); };
function connect() {
  clearTimeout(retryT);
  if (ES) { try { ES.close(); } catch (_) {} ES = null; }
  let es;
  try { es = ES = new EventSource("api/events"); } catch (_) { retryT = setTimeout(connect, 3000); return; }
  es.onopen = () => offShow(false);
  es.onmessage = (e) => { offShow(false); try { onState(JSON.parse(e.data)); } catch (_) {} };
  es.onerror = () => { if (es !== ES) return; offShow(true); es.close(); ES = null; retryT = setTimeout(connect, 2500); };
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && (!ES || ES.readyState === 2)) connect(); });
function onState(s) {
  if (s.preview) { s.source = null; s.state = "stop"; }   // a 5-second listen from the radio search: no player, no card
  { const h = document.documentElement, was = h.classList.contains("STBY");   // standby
    h.classList.toggle("STBY", !!s.standby);
    if (s.standby && !was && KIOSK) { try { showVU(false); showSaver(false); } catch (_) {} }
    if (!s.standby && was) { lastTouch = Date.now(); } }
  { const h = document.documentElement, was = h.classList.contains("NO-LINEIN"); h.classList.toggle("NO-LINEIN", !s.linein); if (was !== !s.linein) { _ihDotsLast = null; try { ihDots(); } catch (_) {} } }
  const prevKey = S.source + "|" + S.title + "|" + S.file;
  const nd = s.nudge || {};
  // the music library changed (USB stick in / out, scan finished): forget the cached albums
  if (s.libkey !== undefined && S.libkey !== undefined && s.libkey !== S.libkey && !String(s.libkey).endsWith("u")) {
    ALBUMS = null;
    if (libOpen && (tab === "albums" || tab === "artists")) {
      view = null; setTimeout(() => renderList(true), 0);
    }
  }
  S = s; recvAt = Date.now();
  for (const p of PLUG) if (p.state) { try { p.state(); } catch (e) { console.error(e); } }
  if (nd.t && nd.t !== lastNudge) {
    const first = lastNudge === null; lastNudge = nd.t;
    if (!first && KIOSK) onNudge(nd);
  }
  // something new started playing (other source, station or album): leave the home screen for the player
  // (also when nothing played before, e.g. started from a phone; only the very first state after loading is skipped)
  const pk = S.source ? [S.source, S.station || S.album || S.from || ""].join("|") : "";
  if (pk !== playKey) { bigPending = !!pk && stateSeen; playKey = pk; }
  if (bigPending && S.source && S.state !== "stop") {          // may still be buffering when the source appears
    bigPending = false; homeForced = false;
    if (libOpen && !settingsOpen) openLib(false);              // the big player replaces an open library
  }
  stateSeen = true;
  if (s.state === "play") lastPlaying = Date.now();
  if (S.state === "play" && chipPrev !== "play") { chipOff = null; chipOffSave(); }   // music (re)started: the small card may show again
  chipPrev = S.state;
  route();
  renderPlayer();
  renderHomeHints();
  if (libOpen) { paintNowChip("l"); ahSync(); }
  try { floatSync(); } catch (_) {}
  if (libOpen && prevKey !== S.source + "|" + S.title + "|" + S.file) markCurrent();
}

/* ============================================================ player */
const SRC_LABEL = { radio: ["radio", "Radio"], music: ["folder", "My music"], airplay: ["airplay", "AirPlay 2"], bluetooth: ["bt", "Bluetooth"], upnp: ["tidal", "Tidal · Qobuz"], cd: ["cd", "CD"], phono: ["vinyl", "Turntable"], aux: ["aux", "AUX"] };
let curArt = null, artFront = "a", lastTitleKey = "";
// covers that failed to load, with the time: tried again after 20 s (the music player may just have been restarting)
const artFailed = new Map();
const artBad = (u) => { const t0 = artFailed.get(u); if (t0 && Date.now() - t0 > 20000) { artFailed.delete(u); return false; } return !!t0; };
/* the cover, blurred and large, melting into the background behind the player */
let ambFront = "a", ambUrl = null;
/* cover behind the player: "off", "soft" (the classic glow beside the cover) or "full" (a faint wash over the whole screen);
   old true = soft (the look it always had), old false = off */
function ambMode() { const a = (CFG.display || {}).ambient; return a === false || a === "off" ? "off" : a === "full" ? "full" : "soft"; }
/* The blurred cover behind everything used to be blurred by the graphics chip again for every single picture on the screen –
   a big blur, 60 times a second, exactly while something moves over it. Now it is blurred once, into a small picture. */
const softC = new Map();
async function softBg(el, url, live = () => true) {
  el.style.removeProperty("filter"); el.style.backgroundImage = `url("${url.replace(/"/g, "%22")}")`; el.dataset.soft = url;
  try {
    const cs = getComputedStyle(el), fl = cs.filter, m = /blur\(([\d.]+)px\)/.exec(fl), px = m ? +m[1] : 0; if (px < 6) return;
    // a mirrored second half (ultrawide): only where both halves have the same size, otherwise the live blur stays
    const two = !["none", "normal", ""].includes(getComputedStyle(el, "::after").content); if (two && !/^[\d.]+px/.test(cs.backgroundSize)) return;
    const cv = document.createElement("canvas"), cx = cv.getContext("2d"); if (!("filter" in cx)) return;      // older browsers keep the live blur
    const W = el.offsetWidth || innerHeight, H = el.offsetHeight || innerHeight, bs = parseFloat(cs.backgroundSize);
    const disp = /^[\d.]+px/.test(cs.backgroundSize) ? bs : /^100%/.test(cs.backgroundSize) ? W : Math.max(W, H);
    const N = Math.round(Math.min(512, Math.max(96, disp * 4 / px))), key = fl + N + two + url;
    let out = softC.get(key);
    if (!out) {
      const im = new Image(); im.src = url; await im.decode();
      cv.width = cv.height = N; const b = px * N / disp;
      const t = document.createElement("canvas"), M = Math.ceil(b * 3), tx = t.getContext("2d"); t.width = t.height = N + 2 * M;
      // with a second half the edges are continued mirrored, so no seam shows between the two
      const E = two ? [-1, 0, 1] : [0];
      for (const i of E) for (const j of E) { tx.save(); tx.translate(M + i * N + (i ? N : 0), M + j * N + (j ? N : 0)); tx.scale(i ? -1 : 1, j ? -1 : 1); tx.drawImage(im, 0, 0, N, N); tx.restore(); }
      cx.filter = fl.replace(m[0], `blur(${b.toFixed(2)}px)`); cx.drawImage(t, -M, -M);
      out = cv.toDataURL("image/png"); softC.set(key, out); if (softC.size > 24) softC.delete(softC.keys().next().value);
    }
    if (!live() || el.dataset.soft !== url) return;
    const pre = new Image(); pre.src = out; await pre.decode();
    if (!live() || el.dataset.soft !== url) return;
    el.style.backgroundImage = `url("${out}")`; el.style.setProperty("filter", "none", "important");
  } catch (_) {}                                          // a picture from elsewhere: the live blur stays
}
function setAmbient(url, isLogo) {
  if (ambMode() === "off") url = null;
  if (url === ambUrl) return;
  ambUrl = url;
  document.documentElement.classList.toggle("amb-on", !!url);
  const cur = $("#amb-" + ambFront), nxt = $("#amb-" + (ambFront === "a" ? "b" : "a"));
  if (!url) { cur.classList.remove("show"); nxt.classList.remove("show"); return; }
  nxt.classList.toggle("logo", !!isLogo);   // station logos: often white, so a calmer glow
  ambFront = ambFront === "a" ? "b" : "a";
  const go = () => { if (ambUrl !== url) return; nxt.classList.add("show"); cur.classList.remove("show"); };
  Promise.race([softBg(nxt, url), new Promise((ok) => setTimeout(ok, 500))]).then(go);
}
// another player look, theme or screen shape has another blur: made again, a moment after the change
{ let q = 0, was = ""; const look = () => document.documentElement.className.split(" ").filter((c) => /^(PL|TH|BG|L)-/.test(c)).join(" ");
  new MutationObserver(() => { const k = look(); if (k === was) return; const first = !was; was = k; if (first && !ambUrl) return; clearTimeout(q);
    q = setTimeout(() => { for (const x of $$("#amb-a, #amb-b")) if (x.classList.contains("show") && ambUrl) softBg(x, ambUrl); }, 60); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ["class"] }); }
/* the LED strip gets the cover's three main colours straight from the picture already shown here
   (no second download on the player side, so the light changes together with the cover) */
function ledColors(img, url) {
  if (!KIOSK || !url) return;
  try {
    const cv = document.createElement("canvas"); cv.width = cv.height = 40;
    const cx = cv.getContext("2d", { willReadFrequently: true }); cx.drawImage(img, 0, 0, 40, 40);
    const d = cx.getImageData(0, 0, 40, 40).data, bins = {}, W = "#fff0e0";   // black-and-white covers: plain white
    let colourful = 0, lum = 0;
    for (let i = 0; i < d.length; i += 4) lum += (d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11) / 255;
    lum /= d.length / 4;
    // a dark cover on the turntable: the black record melted into it – a soft rim light in the LED's colour
    const dark = lum < .2, glow = (c) => { const h = document.documentElement; h.classList.toggle("DARKART", dark); if (dark) h.style.setProperty("--dglow", c); };
    const hsv = (r, g, b) => { const mx = Math.max(r, g, b), mn = Math.min(r, g, b), df = mx - mn; let h = 0;
      if (df) h = mx === r ? ((g - b) / df) % 6 : mx === g ? (b - r) / df + 2 : (r - g) / df + 4;
      return [((h * 60) + 360) % 360 / 360, mx ? df / mx : 0, mx / 255]; };
    for (let i = 0; i < d.length; i += 4) {
      const [h, sat, v] = hsv(d[i], d[i + 1], d[i + 2]); if (sat > .25 && v > .2) colourful++; if (v < .12) continue;
      const w = Math.pow(sat, 1.5) * v + .02, k = Math.floor(h * 24) % 24, e = bins[k] || (bins[k] = [0, 0, 0, 0]);
      e[0] += w; e[1] += d[i] * w; e[2] += d[i + 1] * w; e[3] += d[i + 2] * w;
    }
    const ord = Object.entries(bins).sort((a, b) => b[1][0] - a[1][0]);
    if (!ord.length || colourful < 1600 * .08) return void (glow(W), post("api/light/colors", { url, colors: [W, W, W] }).catch(() => {}));
    const vivid = (e) => { const [h, sat] = hsv(e[1] / e[0], e[2] / e[0], e[3] / e[0]);
      if (sat < .15) return W;
      const S2 = Math.min(1, sat * 1.35 + .1), f = (n) => { const k = (n + h * 6) % 6; return 1 - S2 * Math.max(0, Math.min(k, 4 - k, 1)); };
      return "#" + [f(5), f(3), f(1)].map((x) => Math.round(x * 255).toString(16).padStart(2, "0")).join(""); };
    const picked = [], ks = [];
    for (const [k, e] of ord) {
      if (ks.some((k0) => Math.min((k - k0 + 24) % 24, (k0 - k + 24) % 24) < 2)) continue;
      if (ks.length && e[0] < ord[0][1][0] * .12) continue;
      ks.push(k); picked.push(vivid(e));
      if (picked.length === 3) break;
    }
    while (picked.length < 3) picked.push(picked[picked.length - 1] || W);
    glow(picked[0]);
    post("api/light/colors", { url, colors: picked }).catch(() => {});
  } catch (_) { /* other-origin picture (canvas blocked): the player works the colours out itself */ }
}
const ARTLOG = [];   // what happened to the cover on this screen – sent to /api/diag for fault finding
const artLog = (m) => { ARTLOG.push(new Date().toTimeString().slice(0, 8) + " " + m); if (ARTLOG.length > 25) ARTLOG.shift(); };
if (KIOSK) setInterval(() => { if (ARTLOG.length) post("api/clientlog", { art: ARTLOG.slice(-25), src: S.source, cover: S.cover, front: artFront,
  cls: ["a", "b"].map((k) => { const e = $("#cv-" + k); return k + ":" + e.className + ":" + (e.complete ? e.naturalWidth : "loading") + ":" + (e.getAttribute("src") || "").slice(-40); }).join(" | "),
  part: $("#p-art").className }).catch(() => {}); }, 5000);
// a station logo on the full-screen look: when its edge is one plain colour, the whole screen gets that colour and the logo
// stands in it without a border; otherwise (white, transparent or a picture) a calm blurred copy fills the screen behind it
function logoEdge(img, url) {
  const p = $("#p-art"); let col = "";
  if (img) {
    p.style.setProperty("--limg", `url("${url.replace(/"/g, "%22")}")`);
    try {
      const N = 32, c = document.createElement("canvas"); c.width = c.height = N; const x = c.getContext("2d", { willReadFrequently: true }); x.drawImage(img, 0, 0, N, N);
      const d = x.getImageData(0, 0, N, N).data, e = [];
      for (let i = 0; i < N; i++) for (const [a, b] of [[i, 1], [i, N - 2], [1, i], [N - 2, i]]) { if (i < 1 || i > N - 2) continue; const k = (b * N + a) * 4; e.push([d[k], d[k + 1], d[k + 2], d[k + 3]]); }
      const m = [0, 1, 2, 3].map((k) => e.map((v) => v[k]).sort((q, w) => q - w)[e.length >> 1]);
      const near = e.filter((v) => v[3] > 250 && Math.abs(v[0] - m[0]) + Math.abs(v[1] - m[1]) + Math.abs(v[2] - m[2]) < 36).length / e.length;
      if (near > .93 && (m[0] * .3 + m[1] * .59 + m[2] * .11) < 150) col = `rgb(${m[0]},${m[1]},${m[2]})`;
    } catch (_) {}
  }
  p.style.setProperty("--ledge", col || "transparent"); p.classList.toggle("ledge", !!col);
}
function setArt(url, isLogo, fallback) {
  const key = (url || "") + (isLogo ? "|L" : "");
  if (key === curArt) return;
  artLog("set " + (url || "none").slice(-50) + (isLogo ? " (logo)" : ""));
  curArt = key;
  const a = $("#cv-" + artFront), b = $("#cv-" + (artFront === "a" ? "b" : "a"));
  if (!url) { a.classList.remove("show"); b.classList.remove("show"); $("#p-art").classList.remove("has"); setAmbient(null); return; }
  // songs from a phone app (Tidal / mConnect, AirPlay): on a new song the old cover goes at once,
  // the new one fades in when it is there – never the previous song's picture over the new song
  if (!isLogo && (S.source === "upnp" || S.source === "airplay" || S.source === "bluetooth" || /upnpcover/.test(url))) { a.classList.remove("show"); $("#p-art").classList.remove("has"); }
  const img = new Image();
  img.onload = () => {
    artLog("loaded " + img.naturalWidth + "x" + img.naturalHeight + (curArt !== key ? " (too late)" : ""));
    if (curArt !== key) return;
    logoEdge(isLogo ? img : null, url);
    b.src = url; b.classList.toggle("logo", !!isLogo); b.classList.add("show"); a.classList.remove("show");
    artFront = artFront === "a" ? "b" : "a"; $("#p-art").classList.add("has");
    setAmbient(url, isLogo);
    ledColors(img, S.cover === url ? url : (S.logo === url ? url : null));
  };
  img.onerror = () => { artLog("FAILED " + url.slice(-50)); if (curArt !== key) return; artFailed.set(url, Date.now()); curArt = null; setTimeout(() => { try { renderPlayer(); } catch (_) {} }, 21000);   // also with the station logo shown – try the song's cover again (the lookup may have failed only for a moment)
    if (fallback) setArt(fallback, true); else { a.classList.remove("show"); $("#p-art").classList.remove("has"); } };
  img.src = url;
}
// own plaque badge (gold HI-RES / silver CD) with the real bit depth / rate when known, e.g. "24/96"
const bqual = (fmt) => {
  const f = String(fmt || ""), d = f.match(/\bDSD\d*/i); if (d) return d[0].toUpperCase();
  const b = f.match(/(\d+) bit/), k = f.match(/([\d.]+) kHz/);
  return b && k ? b[1] + "/" + k[1] : "";
};
// normal lossless files say what they are (FLAC, WAV, ALAC …); "CD" is kept for a real disc in the drive (q "disc")
const LSS = { flac: "FLAC", wav: "WAV", aif: "AIFF", aiff: "AIFF", m4a: "ALAC", alac: "ALAC", ape: "APE", wv: "WV", tak: "TAK" };
const lossName = (file, fmt) => {
  const f = String(file || ""), x = /^https?:/.test(f) ? "" : (f.match(/\.(\w+)$/) || [])[1] || (String(fmt || "").match(/^([A-Z0-9]+)(?: ·|$)/) || [])[1] || "";
  return LSS[x.toLowerCase()] || "FLAC";
};
const badge = (q, fmt, file) => {
  if (q !== "hires" && q !== "cd" && q !== "disc") return "";
  const v = bqual(fmt);
  return `<span class="badge ${q === "hires" ? "hr" : "cd"}"><span class="bh">${q === "hires" ? "HI-RES" : q === "disc" ? "CD" : lossName(file, fmt)}</span>${v ? `<span class="bv"></span><span class="bq">${esc(v)}</span>` : ""}</span>`;
};

function fitTitle() {
  const h = $("#p-title");
  h.style.fontSize = "";
  const base = parseFloat(getComputedStyle(h).fontSize);
  let fs = base;
  h.classList.add("measure");
  const lh = () => parseFloat(getComputedStyle(h).lineHeight) || fs * 1.14;
  const maxLines = document.documentElement.classList.contains("L-square") ? 1 : document.documentElement.classList.contains("L-wide") ? 3 : 2;
  while (fs > base * 0.5 && h.offsetHeight > lh() * maxLines + 4 + fs * 0.08) { fs -= Math.max(1, base * 0.05); h.style.fontSize = fs + "px"; }
  h.classList.remove("measure");
}

/* five player looks – swipe the player left or right to change */
const PL_LOOKS = ["classic", "sbg-led", "sbg-soft", "cover", "full", "full-led", "full-soft", "float", "vinyl"];   // the wave taken out   // "minimal" taken out
// the old "spectrum" look (bars under the title) is replaced by three spectrums behind the whole player
// the turntable has its own look – "Turntable" at first, but the one chosen while a record plays is kept
const plPhono = () => typeof S !== "undefined" && S && S.source === "phono";
// Bluetooth whose sound can't be measured on this player: no spectrum looks, no VU meters
const noVis = () => typeof S !== "undefined" && !!S && S.source === "bluetooth" && !!S.novis;
const plLooks = () => noVis() ? PL_LOOKS.filter((k) => !/^(sbg|full)-/.test(k)) : PL_LOOKS;
const plLook = () => { const k = plLook0(); return plLooks().includes(k) ? k : "classic"; };
const plLook0 = () => { const d = CFG.display || {};
  if (plPhono()) return PL_LOOKS.includes(d.phono_look) ? d.phono_look : "vinyl";
  if (d.player_look === "spectrum") return "sbg-led";
  if (d.player_look === "sbg-wave") return "sbg-soft";
  return PL_LOOKS.includes(d.player_look) ? d.player_look : "classic"; };
let plDotsT = 0;
function plDots() {
  const el = $("#pl-dots"), cur = plLook();
  el.innerHTML = plLooks().map((k) => `<i class="${k === cur ? "on" : ""}"></i>`).join("");
  el.classList.add("show"); clearTimeout(plDotsT); plDotsT = setTimeout(() => el.classList.remove("show"), 1800);
}
async function plSet(step) {
  const L = plLooks(), i = L.indexOf(plLook()), k = L[(i + step + L.length) % L.length];
  const key = plPhono() ? "phono_look" : "player_look";
  CFG.display = CFG.display || {}; CFG.display[key] = k;
  const html = document.documentElement;
  PL_LOOKS.forEach((x) => html.classList.toggle("PL-" + x, x === k));
  try { specSync(); } catch (_) {}
  plDots();
  post("api/config", { display: { [key]: k } }).catch(() => {});
}
(() => {
  let x0 = null, y0 = 0, t0 = 0;
  const P = $("#player");
  P.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, input, .bar, #vol-pop, .p-vol-inline, a, #f-now") || onDisc(e.target)) { x0 = null; return; }
    x0 = e.clientX; y0 = e.clientY; t0 = Date.now();
  });
  P.addEventListener("pointerup", (e) => {
    if (x0 == null || e.pointerType === "touch") return;     // touch: handled by the touch events below
    const dx = e.clientX - x0, dy = e.clientY - y0; x0 = null;
    if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 1.6 && Date.now() - t0 < 900) { swallowClick = Date.now() + 300; plSet(dx < 0 ? 1 : -1); }
  });
  P.addEventListener("pointercancel", () => (x0 = null));
  // touch screens – the browser took the sideways move for itself (pointer "cancel"): also listen to touch
  let tx = null, ty = 0, tt = 0;
  P.addEventListener("touchstart", (e) => {
    const t = e.touches[0];
    if (e.touches.length !== 1 || e.target.closest("button, input, .bar, #vol-pop, .p-vol-inline, a, #f-now") || onDisc(e.target)) { tx = null; return; }
    tx = t.clientX; ty = t.clientY; tt = Date.now();
  }, { passive: true });
  P.addEventListener("touchend", (e) => {
    if (tx == null) return;
    const t = e.changedTouches[0], dx = t.clientX - tx, dy = t.clientY - ty; tx = null; x0 = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5 && Date.now() - tt < 1200) { swallowClick = Date.now() + 300; plSet(dx < 0 ? 1 : -1); }
  }, { passive: true });
})();
function renderPlayer() {
  if (screen !== "player" || !S.source) return;
  const p = $("#player");
  const [icn, label] = SRC_LABEL[S.source] || ["note", ""];
  let src = label;
  if (S.source === "radio") src = "Radio · " + (S.station_name || "");
  else if (S.source === "upnp") src = S.from || label;
  else if (S.from && ["airplay", "bluetooth"].includes(S.source) && !(S.source === "bluetooth" && !S.title)) src = label + " · " + S.from;
  const srcHtml = ic(icn) + "<span>" + esc(src) + "</span>";
  $("#p-src").innerHTML = srcHtml; $("#p-src2").innerHTML = srcHtml;
  $("#cv-ph").innerHTML = ic(S.source === "radio" ? "radio" : S.source === "bluetooth" ? "bt" : S.source === "phono" ? "vinyl" : S.source === "cd" ? "cd" : S.source === "aux" ? "aux" : "note")
    + '<img class="cv-logo" src="logo-one.png" alt="">';       // on the turntable the label of the record shows the logo
  { const h = document.documentElement, k = plLook(); if (!h.classList.contains("PL-" + k)) { PL_LOOKS.forEach((x) => h.classList.toggle("PL-" + x, x === k)); try { specSync(); } catch (_) {} } }
  const isLine = S.source === "phono" || S.source === "aux";
  const lineSong = isLine && S.artist;              // a recognised record – its song, artist and album, not "Turntable"
  const title = isLine && !lineSong ? t(S.source === "phono" ? "Turntable" : "AUX") : S.title || (S.source === "bluetooth" ? "Connected" : "—");
  const key = [title, S.q, S.fmt, document.documentElement.className].join("|");
  if (key !== lastTitleKey) {
    lastTitleKey = key;
    const i = title.lastIndexOf(" ");
    $("#p-title").innerHTML = S.q ? esc(title.slice(0, i + 1)) + '<span class="nw">' + esc(title.slice(i + 1)) + badge(S.q, S.fmt, S.file) + "</span>" : esc(title);
    fitTitle();
  }
  $("#p-artist").textContent = isLine && !lineSong ? (S.source === "phono" ? "Phono · " : "Line in · ") + (S.from || "USB") : S.artist || (S.source === "bluetooth" && !S.title ? S.from || "" : "");   // "Connected" + the device name under it
  $("#p-sub").textContent = S.source === "radio" ? (S.artist ? (S.album || "") : (S.info || "Live radio")) : [S.album, S.year].filter(Boolean).join(" · ");
  $("#p-fmt").textContent = S.fmt || "";
  p.classList.toggle("src-bt", S.source === "bluetooth");
  if (typeof VR !== "undefined") VR.paint();                 // the record button on the turntable page
  p.classList.toggle("is-live", !!S.live);
  p.classList.toggle("no-bar", S.source === "airplay");      // AirPlay is wound on the phone – no bar that does nothing
  p.classList.toggle("no-seek", !S.duration || S.source === "airplay" || S.source === "bluetooth" || S.source === "phono" || S.source === "aux");
  p.classList.toggle("no-skip-line", S.source === "phono" || S.source === "aux");
  p.classList.toggle("no-skip", S.source === "radio" && (S.length || 0) <= 1);
  $("#b-play").innerHTML = ic(S.state === "play" ? "pause" : "play");
  document.documentElement.classList.toggle("PLAYING", S.state === "play" || armDrop > Date.now() || !!(scrHold && !scrHold.still && Date.now() < scrHold.until));
  const modes = S.source === "music" || S.source === "cd";
  for (const [id, on, name] of [["#b-shuf", S.random, "Shuffle"], ["#b-rep", S.repeat, "Repeat"]]) {
    const b = $(id); b.hidden = !modes; b.classList.toggle("on", !!on); b.setAttribute("aria-pressed", !!on); b.title = name + (on ? " on" : " off");
  }
  // cover
  if (S.source === "radio") {
    const logo = S.logo || null;
    if (S.cover && !artBad(S.cover)) setArt(S.cover, false, logo); else setArt(logo, true);
  } else setArt(S.cover || null, false);
  // volume
  const vol = S.volume;
  $("#b-vol").style.visibility = vol >= 0 ? "" : "hidden";
  $("#vol-inline").style.visibility = vol >= 0 ? "" : "hidden";
  if (!volOpen && vol >= 0) setVolUI(vol);
  tick();
}
// the colour of the tone arm – a short tap on the arm goes to the next one, kept on the player (display.arm)
const ARMS = ["silver", "graphite", "gold", "black"];
const armLook = () => { const k = (CFG.display || {}).arm; return ARMS.includes(k) ? k : "silver"; };
const armShow = () => { const e = $("#p-arm"), k = armLook(); if (e._l !== k) { e._l = k; ARMS.forEach((x) => e.classList.toggle("arm-" + x, x === k)); } };
(() => {
  let d = null;
  const hit = $("#p-arm .hit");
  hit.addEventListener("pointerdown", (e) => { d = [e.clientX, e.clientY, Date.now()]; });
  hit.addEventListener("pointerup", (e) => {
    const t = d; d = null;
    if (!t || Date.now() - t[2] > 600 || Math.hypot(e.clientX - t[0], e.clientY - t[1]) > 14) return;
    const k = ARMS[(ARMS.indexOf(armLook()) + 1) % ARMS.length];
    CFG.display = CFG.display || {}; CFG.display.arm = k; armShow();
    post("api/config", { display: { arm: k } }).catch(() => {});
  });
})();
// after turning the record (or dragging the bar) while paused the arm stays on the record at that place, until the song goes on
let armStay = "";
const armKey = () => [S.source, S.file, S.title, S.duration].join("|");
function armTick(frac, hand) {
  // the turntable's tone arm follows the song – outer groove at the start, near the label at the end;
  // lifted off the record when paused; live radio: in the middle
  const a = $(".p-arm i"); if (!a || !document.documentElement.classList.contains("PL-vinyl")) return;
  // placed by the record itself (its middle and radius R): the needle stands on the first groove at .955 R when the song
  // starts and next to the label at .47 R when it ends – worked out from the triangle pivot – middle of the record – needle
  const art = $("#p-art"), R = art.offsetWidth / 2, q = art.getBoundingClientRect(), z = $("#player").getBoundingClientRect();
  if (!R) return;
  armShow();
  const cx = q.left + q.width / 2 - z.left, cy = q.top + q.height / 2 - z.top, k = [R, cx, cy].map(Math.round).join();
  const PX = 1.08, PY = .76, L = 1.22, u = L * R / 70.1;                       // pivot right of / above the middle, length of the arm (all in R)
  if (a._k !== k) {
    a._k = k; a.style.width = 24 * u + "px"; a.style.height = 90 * u + "px";
    a.style.left = cx + PX * R - 12 * u + "px"; a.style.top = cy - PY * R - 18 * u + "px";
  }
  const D = Math.hypot(PX, PY), r = .955 - .485 * Math.max(0, Math.min(1, frac == null ? .45 : frac));
  if (S.state === "play") armStay = "";
  const deg = !hand && S.state !== "play" && armDrop < Date.now() && armStay !== armKey() ? -3
    : (Math.atan2(PX, PY) - Math.acos((D * D + L * L - r * r) / (2 * D * L)) - Math.atan2(9.94, 69.4)) * 180 / Math.PI;
  a.style.transform = `rotate(${deg.toFixed(2)}deg)`;
}
function tick() {
  if (SCR || BARD) return;                                // the hand is on the record: scratch() draws the time
  if (scrHold) {
    if (Date.now() < scrHold.until && S.duration) { scrShow(Math.min(S.duration, scrHold.el + (scrHold.still ? 0 : (Date.now() - scrHold.at) / 1000))); return; }
    scrHold = null;
  }
  if (screen === "player" && S.source && S.live) armTick(null);
  if (screen !== "player" || !S.source || S.live) return;
  let el = (S.elapsed || 0) + (S.state === "play" ? (Date.now() - recvAt) / 1000 : 0);
  if (S.duration) el = Math.min(el, S.duration);
  $("#t-el").textContent = S.duration ? fmtT(el) : "";
  $("#t-du").textContent = S.duration ? fmtT(S.duration) : "";
  $("#bar-fill").style.width = S.duration ? (el / S.duration * 100) + "%" : "0";
  armTick(S.duration ? el / S.duration : null);
}
setInterval(tick, 250);

// turntable – touch the record like a real one: the music stops under the hand, turning the record
// forwards/backwards moves in the song (one turn ≈ 3 s), letting go plays on from there
let SCR = null;
const SCR_SEC = 10;                                   // one turn ≈ 10 s
let scrHold = null;                                   // after letting go: keep the arm/time where the hand left them until the player catches up
function discOk() {
  return document.documentElement.classList.contains("PL-vinyl") && S.source && !S.live && S.duration
    && S.source !== "airplay" && S.source !== "bluetooth";
}
function scrShow(el) {
  $("#t-el").textContent = fmtT(el);
  $("#bar-fill").style.width = (el / S.duration * 100) + "%";
  armTick(Math.min(1, el / S.duration), true);              // the same place as while playing (was the old arm's angle: it jumped away and back)
}
function onDisc(t) { return !!(t && t.closest && t.closest("#p-art")) && discOk(); }
(() => {
  const art = $("#p-art"), html = document.documentElement;
  const ang = (e) => { const r = art.getBoundingClientRect(); return Math.atan2(e.clientY - (r.top + r.height / 2), e.clientX - (r.left + r.width / 2)) * 180 / Math.PI; };
  const show = scrShow;
  art.addEventListener("pointerdown", (e) => {
    if (!discOk() || libOpen) return;
    e.preventDefault(); e.stopPropagation();
    const m = getComputedStyle(art).transform;
    let a0 = 0;
    if (m && m !== "none") { const v = m.match(/matrix\(([^)]+)\)/); if (v) { const [a, b] = v[1].split(",").map(Number); a0 = Math.atan2(b, a) * 180 / Math.PI; } }
    let el = (S.elapsed || 0) + (S.state === "play" ? (Date.now() - recvAt) / 1000 : 0);
    el = Math.min(el, S.duration);
    SCR = { id: e.pointerId, play: S.state === "play", el0: el, el, rot: a0, last: ang(e), moved: 0 };
    html.classList.add("SCR");
    art.style.transform = `rotate(${a0}deg)`;
    try { art.setPointerCapture(e.pointerId); } catch (_) {}
    if (SCR.play) { S.state = "pause"; SCR.p = cmd("toggle"); }
    show(el);
  });
  art.addEventListener("pointermove", (e) => {
    if (!SCR || e.pointerId !== SCR.id) return;
    let a = ang(e), d = a - SCR.last; SCR.last = a;
    if (d > 180) d -= 360; else if (d < -180) d += 360;
    SCR.rot += d; SCR.moved += Math.abs(d);
    SCR.el = Math.max(0, Math.min(S.duration - 1, SCR.el + d / 360 * SCR_SEC));
    art.style.transform = `rotate(${SCR.rot}deg)`;
    show(SCR.el);
  });
  const up = async (e) => {
    if (!SCR || e.pointerId !== SCR.id) return;
    const s = SCR; SCR = null;
    const r = ((s.rot % 360) + 360) % 360;
    art.style.transform = "";
    art.style.animationDelay = `-${(r / 360 * 8).toFixed(3)}s`;    // the record keeps turning from where the hand left it
    html.classList.remove("SCR");
    swallowClick = Date.now() + 300;
    S.elapsed = s.el; recvAt = Date.now();
    if (s.play) { scrHold = { el: s.el, at: Date.now(), until: Date.now() + 6000 }; S.state = "play"; html.classList.add("PLAYING"); }
    else armStay = armKey();
    if (s.p) await s.p.catch(() => {});
    if (s.moved > 4) await cmd("seek", s.el.toFixed(2));
    if (s.play) { await cmd("toggle"); if (scrHold) scrHold.until = Date.now() + 1500; }
    tick();
  };
  art.addEventListener("pointerup", up);
  art.addEventListener("pointercancel", up);
})();

// a button press that fails while the music player restarts for a moment is sent again once, 2 s later
const cmd = (c, v) => post("api/cmd", { cmd: c, value: v }).then(onState).catch(() =>
  new Promise((r) => setTimeout(r, 2000)).then(() => post("api/cmd", { cmd: c, value: v })).then(onState).catch((e) => toast(e.message)));
// turntable – pressing play first lays the tone arm on the record, the music starts when it lands
var armDrop = 0;
$("#b-play").onclick = () => {
  const html = document.documentElement;
  if (!html.classList.contains("PL-vinyl") || S.state === "play" || armDrop > Date.now()) return cmd("toggle");
  armDrop = Date.now() + 4000;                        // held until the player answers (no lift-off flicker)
  html.classList.add("PLAYING");                      // the record starts turning first
  armTick(S.live || !S.duration ? null : Math.min(1, (S.elapsed || 0) / S.duration));
  setTimeout(() => cmd("toggle").finally(() => { armDrop = 0; }), 950);
};
$("#b-prev").onclick = () => cmd("previous");
$("#b-next").onclick = () => cmd("next");
$("#b-shuf").onclick = () => cmd("random");
$("#b-rep").onclick = () => cmd("repeat");
/* the song's bar – put a finger on it (also a little above or below) and drag: the bar and the time follow the
   finger, the music jumps there when it is let go */
let BARD = null;
(() => {
  const bar = $("#bar"), tip = $("#bar-tip");
  const at = (e) => { const r = bar.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)); };
  const draw = (f) => { const el = Math.min(f * S.duration, Math.max(0, S.duration - 1)); BARD.el = el; scrShow(el); tip.textContent = fmtT(el); tip.style.left = `clamp(28px, ${(f * 100).toFixed(2)}%, calc(100% - 28px))`; };
  bar.addEventListener("pointerdown", (e) => {
    if (!S.duration || S.live || (e.pointerType === "mouse" && e.button)) return;
    e.preventDefault(); e.stopPropagation();
    BARD = { id: e.pointerId, el: 0 };
    try { bar.setPointerCapture(e.pointerId); } catch (_) {}
    bar.classList.add("drag"); draw(at(e));
  });
  bar.addEventListener("pointermove", (e) => { if (BARD && e.pointerId === BARD.id && S.duration) { e.stopPropagation(); draw(at(e)); } });
  const end = (e, go) => {
    if (!BARD || e.pointerId !== BARD.id) return;
    e.stopPropagation();
    const el = BARD.el; BARD = null; bar.classList.remove("drag");
    if (!go || !S.duration) return tick();
    S.elapsed = el; recvAt = Date.now(); if (S.state !== "play") armStay = armKey();
    scrHold = { el, at: Date.now(), until: Date.now() + 2500, still: S.state !== "play" };   // stays there until the player has caught up
    const mine = scrHold;
    cmd("seek", el.toFixed(2)).then(() => { if (scrHold === mine) mine.until = Math.min(mine.until, Date.now() + 700); });
    tick();
  };
  bar.addEventListener("pointerup", (e) => end(e, true));
  bar.addEventListener("pointercancel", (e) => end(e, false));
  ["touchstart", "touchmove", "touchend", "click"].forEach((n) => bar.addEventListener(n, (e) => e.stopPropagation(), { passive: true }));   // no swipe to another look, no "back"
})();

/* ---------- volume */
let volOpen = false, volHide, volSend;
function setVolUI(v) {
  if ($("#hvol").classList.contains("on") && !$("#htrack").matches(":active")) hvolUI(v);
  $("#vfill").style.height = v + "%"; $("#vknob").style.bottom = v + "%"; $("#vval").textContent = v;
  if (document.activeElement !== $("#vol-range")) $("#vol-range").value = v;
  $("#b-vol").innerHTML = ic(v === 0 ? "mute" : "vol");
}
let volLast = 0;
function sendVol(v) {             // while dragging: send right away (at most every 60 ms), and the final value at the end
  clearTimeout(volSend);
  const now = Date.now();
  if (now - volLast > 60) { volLast = now; cmd("volume", v); }
  else volSend = setTimeout(() => { volLast = Date.now(); cmd("volume", v); }, 60);
}
function showVol(on) {
  volOpen = on;
  const pop = $("#vol-pop");
  if (on) {
    const b = $("#b-vol").getBoundingClientRect();
    pop.style.left = (b.left + b.width / 2 - pop.offsetWidth / 2) + "px";
    pop.style.top = Math.max(8, b.top - pop.offsetHeight - 12) + "px";
  }
  pop.classList.toggle("on", on); $("#b-vol").classList.toggle("on", on);
  clearTimeout(volHide); if (on) volHide = setTimeout(() => showVol(false), 3500);
}
$("#b-vol").onclick = (e) => { e.stopPropagation(); showVol(!volOpen); };
(() => {
  const tr = $("#vtrack"), pop = $("#vol-pop"); let drag = false;
  const at = (e) => {
    const r = tr.getBoundingClientRect();
    const v = Math.round(Math.max(0, Math.min(1, (r.bottom - e.clientY) / r.height)) * 100);
    setVolUI(v); sendVol(v); clearTimeout(volHide); volHide = setTimeout(() => showVol(false), 3500);
  };
  pop.addEventListener("pointerdown", (e) => { drag = true; pop.setPointerCapture(e.pointerId); at(e); });
  pop.addEventListener("pointermove", (e) => drag && at(e));
  pop.addEventListener("pointerup", () => (drag = false));
  pop.addEventListener("pointercancel", () => (drag = false));
})();
$("#vol-range").addEventListener("input", (e) => sendVol(+e.target.value));
document.addEventListener("pointerdown", (e) => { if (volOpen && !e.target.closest("#vol-pop,#b-vol")) showVol(false); });

/* ============================================================ home */
/* ---- modern home: greeting, clock, weather, quick radio */
let wNow = null;
function homeClock() {
  const d = new Date(), h = d.getHours(), h12 = CFG.clock && CFG.clock.clock_24h === false;
  $("#h-cap").textContent = h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : h < 22 ? "Good evening" : "Good night";
  const tm = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: h12 }).replace(/\s?[ap]m$/i, "");
  $("#h-time").innerHTML = tm.split(":").map((x) => `<span>${x}</span>`).join("");
  $("#h-ampm").textContent = h12 ? (h < 12 ? "AM" : "PM") : "";
  // calendar
  const key = d.toDateString();
  if ($("#w-cal").dataset.k !== key) {
    $("#w-cal").dataset.k = key;
    $("#cal-wd").textContent = d.toLocaleDateString(I18N.loc, { weekday: "long" });
    $("#cal-d").textContent = d.getDate();
    $("#cal-m").textContent = d.toLocaleDateString(I18N.loc, { month: "long" });
    const first = new Date(d.getFullYear(), d.getMonth(), 1), off = (first.getDay() + 6) % 7, days = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
    let g = [0, 1, 2, 3, 4, 5, 6].map((i) => [new Date(2024, 0, 1 + i).toLocaleDateString(I18N.loc, { weekday: "narrow" }).toUpperCase(), i]).map(([x, i]) => `<i class="hd${i > 4 ? " we" : ""}">${x}</i>`).join("");
    for (let i = 0; i < off; i++) g += "<i></i>";
    for (let n = 1; n <= days; n++) g += `<i class="${n === d.getDate() ? "today" : ""}${(off + n - 1) % 7 > 4 ? " we" : ""}">${n}</i>`;
    $("#cal-grid").innerHTML = g;
  }
  // weather
  const wx = $("#w-wx");
  wx.classList.toggle("off", !wNow);
  if (wNow) {
    $("#wx-ic").innerHTML = wNow.ico || W_SVG[wNow.icn];
    $("#wx-t").textContent = wNow.t + "°";
    $("#wx-mm").textContent = wNow.hi != null ? `${wNow.hi}° / ${wNow.lo}°` : "";
    $("#wx-city").textContent = [wNow.desc, wNow.city].filter(Boolean).join(" · ");
    $("#wx-fc").innerHTML = (wNow.fc || []).map((f) => `<div><small>${f.d}</small>${W_SVG[f.icn]}<b>${f.hi}°</b><small>${f.lo}°</small></div>`).join("");
  } else {
    $("#wx-t").textContent = "--°"; $("#wx-city").textContent = CFG.weather.enabled === false ? "Turned off" : "Loading…"; $("#wx-fc").innerHTML = "";
  }
}
/* the radio and music widgets show station logos and album covers */
let wMediaT = 0;
async function homeMedia() {
  if (Date.now() - wMediaT < 5 * 60 * 1000) return;
  wMediaT = Date.now();
  try {
    const al = await api("api/albums");
    $("#t-music").textContent = Array.isArray(al) && al.length ? al.length + " albums" : "USB · network folder";
  } catch (_) {}
}
setInterval(() => { if (screen === "home") homeClock(); }, 5000);
function renderHomeHints() {
  if (screen !== "home") return;
  $("#t-bt").textContent = S.bt_connected ? "Connected: " + S.bt_connected : "Pair a device";
  $("#home-hint").textContent = S.mpd_ok === false ? "The music service is starting…" : "";
  const now = !!S.source;
  $("#h-now").hidden = !now;
  homeClock(); homeMedia();
  if (CFG.weather.enabled !== false && Date.now() - wLoaded > 10 * 60 * 1000) loadWeather().then(homeClock);
  paintNowChip("h");
  if (document.documentElement.classList.contains("HS-icons")) paintNowChip("ih");
}
/* the small "now playing" card: on the home screen (h) and over the full-screen library (l) */
// chipOff: the small card was cleared with ✕ – remembered over a restart too, until music plays again
let chipOff = (() => { try { return localStorage.getItem("uw-chipoff") || null; } catch (_) { return null; } })(), chipPrev = "", chipStopped = !!chipOff;
function chipOffSave() { try { chipOff ? localStorage.setItem("uw-chipoff", chipOff) : localStorage.removeItem("uw-chipoff"); } catch (_) {} }
function paintNowChip(p) {
  const chip = $("#" + p + "-now");
  if (chipOff) {                                    // stays away until music is started again
    if (S.state !== "play") chipStopped = true;
    else if (chipStopped) { chipOff = null; chipStopped = false; chipOffSave(); }
  }
  // a stopped player with nothing to show (e.g. right after a restart) gives no empty card
  const live = S.state === "play" || S.state === "pause";
  const now = !!S.source && live && !chipOff;     // only while something plays or is paused – never after a restart
  if (p !== "f") { chip.hidden = true; try { floatSync(); } catch (_) {} return; }   // no cards any more – only the small cover in the corner
  chip.hidden = !now;
  if (p !== "f") { try { floatSync(); } catch (_) {} }
  if (!now) return;
  if (p !== "f" && !chip.querySelector(".nc-x")) {                                   // ✕ on every copy of the card: clears it everywhere
    const x = document.createElement("span"); x.className = "nc-x"; x.setAttribute("role", "button"); x.setAttribute("aria-label", "Stop and close");
    x.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M7 7l10 10M17 7L7 17"/></svg>';
    x.addEventListener("click", (e) => { e.stopPropagation(); e.preventDefault(); chipOff = "x"; chipStopped = false; chipOffSave(); ["h", "ih", "l", "f"].forEach(paintNowChip); cmd("stop"); });   // ✕ = hide the card and stop playing
    chip.appendChild(x);
  }
  $("#" + p + "-now-t").textContent = S.title || (SRC_LABEL[S.source] || [])[1] || "";
  $("#" + p + "-now-s").textContent = (S.source === "radio" ? [S.artist, S.station_name] : [S.artist, S.album]).filter(Boolean).join(" · ") || (SRC_LABEL[S.source] || [])[1] || "";
  chip.classList.toggle("paused", S.state !== "play");
  const art = (S.cover && !artBad(S.cover) ? S.cover : null) || S.logo || null;
  const box = $("#" + p + "-now-art");
  if (box.dataset.src !== (art || "")) {
    box.dataset.src = art || "";
    box.innerHTML = art ? `<img src="${esc(art)}" alt="">` : ic(S.source === "radio" ? "radio" : "note");
    const im = box.querySelector("img");
    if (im) im.onerror = () => { if (S.logo && im.src.indexOf(S.logo) < 0) im.src = S.logo; else { box.innerHTML = ic("note"); } };
  }
}
// the small cover of the "now playing" chip flies into the player's big cover
async function chipToPlayer(p) {
  if (p !== "l") playerFrom = null;
  const box = $("#" + p + "-now-art"), im = box && box.querySelector("img");
  return flyToPlayer(im && im.complete && im.naturalWidth ? im.currentSrc : "", box && box.getBoundingClientRect());
}
// the player's own "back": to where it was opened from (the list it came out of, else the home screen)
let playerFrom = null;
// always the same way back, however the player was reached:
// my music → the album that is playing → the albums → home; radio → the stations → home; anything else → home
$("#p-back").onclick = async () => {
  // also used when the list has ended – then the last song played tells where it came from
  const P = S.source ? S : (LASTP || S);
  // right after picking a station the player may not know yet that the radio is on (a slow player
  // still says "my music" for a moment) – then the list it was opened from decides
  const pf = playerFrom; playerFrom = null;
  for (const p of PLUG) if (p.mine(P, pf)) return p.back(P);     // first: its songs are web addresses too, like a radio
  const radio = P.source === "radio" || (/^https?:/.test(P.file || "") && P.source !== "upnp") || (pf && pf.tab === "radio" && Date.now() - (pf.t || 0) < 20000);
  if (radio) {
    // like the albums – the station's logo flies from the player back into its place in the list
    const pa = $("#p-art"), img = pa && [...pa.querySelectorAll("img.cv")].find((x) => x.src && +getComputedStyle(x).opacity > .5) || null;
    const from = pa && pa.getBoundingClientRect(), sid = P.station;
    const k0 = STATIONS ? STATIONS.findIndex((x) => x.id === sid) : -1;
    const src = (img && img.src) || (k0 >= 0 && STATIONS[k0].logo) || "";
    // the flying picture is put on screen BEFORE the list appears, right where the player's cover is –
    // so there is no frame with the list and the logo already in its place before the flight starts
    let fl = null;
    if (src && from && from.width > 8 && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      fl = flyPin(src, from, getComputedStyle(pa).borderRadius);
    }
    const drop = () => { if (fl) { fl.remove(); fl = null; } };
    // the grid comes back exactly as it was left: no sliding in, no tiles fading in – only the logo flies
    const H = document.documentElement; H.classList.add("lib-still");
    tab = "radio"; view = null; $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === "radio"));
    const rb = RBACK; const spot = () => { const li = rb && $(`#list li[data-st="${rb.i}"]`); if (li) $("#list").scrollTop = li.offsetTop - rb.off; };
    if (rb) rootPos.radio = null;
    // the list still on the page is laid out for the closed library (other tile sizes) – it is kept out of
    // sight until the new one is drawn, and not scrolled (that moved the saved spot); the flying logo covers the gap
    const L0 = $("#list");
    L0.style.opacity = "0"; listBusy = Date.now();
    const hideCur = () => { const li0 = k0 >= 0 ? $(`#list li[data-st="${k0}"]`) : $("#list li.cur"), t0 = li0 && $(".th", li0); if (t0) t0.style.visibility = "hidden"; return t0; };
    try { await openLib(true); } catch (_) {}
    hideCur();
    // wait until the tiles have their final size (the library has just changed to full screen), then show it
    if (rb) { for (let i = 0, h = -1; i < 12; i++) { await raf2(); if (L0.scrollHeight === h) break; h = L0.scrollHeight; spot(); } spot(); }
    hideCur(); await shown(250); L0.style.opacity = ""; fadeIn(L0, 320);
    setTimeout(() => H.classList.remove("lib-still"), 700);
    const th = hideCur();
    if (!th || !fl) { drop(); if (th) th.style.visibility = ""; return; }
    { const lr0 = $("#list").getBoundingClientRect(), r0 = th.getBoundingClientRect();
      if (!rb && (r0.top < lr0.top || r0.bottom > lr0.bottom)) th.closest("li").scrollIntoView({ block: "nearest", behavior: "instant" }); }
    const to = th.getBoundingClientRect(), rTo = getComputedStyle(th).borderRadius || "10px";
    const f0 = fl; fl = null;
    flyTo(f0, from, to, () => { th.style.visibility = ""; }, rTo);
    setTimeout(() => { th.style.visibility = ""; }, 1600);
    return;
  }
  if (P.source === "music" && P.file) {
    try {
      ALBUMS = ALBUMS || await api("api/albums");
      const dir = P.file.replace(/\/[^/]*$/, "");
      const a = ALBUMS.find((x) => x.dir && x.dir === dir) || ALBUMS.find((x) => x.album === P.album && (!P.artist || x.artist === P.artist || (x.file || "").startsWith(dir)))
        || ALBUMS.find((x) => x.album === P.album);
      // set the album first and open the library once – two draws at the same time could leave the plain
      // album list on screen under the album's name
      if (libOpen) rootSave(true);
      tab = "albums"; $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === "albums"));
      view = a ? { type: "album", a, parent: null } : null; $("#list").scrollTop = 0; if (a) albFrom = {};
      if (libOpen) await renderList(true); else openLib(true);
      return;
    } catch (_) {}
  }
  goHome();
};
// the player's refresh button does both: re-reads the music folders (like the library's button)
// and refreshes the screen – cover, title, lists
$("#p-back2").onclick = () => $("#p-back").click();   // phones – the same "back" in the top row
$("#p-reload").onclick = () => {
  const b = $("#p-reload"); if (b.classList.contains("spin")) return;
  b.classList.add("spin"); setTimeout(() => b.classList.remove("spin"), 12000);
  try { artFailed.clear(); } catch (_) {}
  ALBUMS = null; STATIONS = null; lastTitleKey = ""; curArt = null;
  $("#lib-scan").click();
  renderPlayer(); setTimeout(renderPlayer, 1500);
};
let RBACK = null;    // exactly where the station list stood when a station was picked
// taken at the very touch – starting the station redraws the list (to mark it), which could already have
// moved it by the time the player opened, so further down the list it came back in the wrong place
// only a touch on a station counts, and it is kept as "this tile, this far from the top", not as a number of pixels
$("#list").addEventListener("pointerdown", (e) => {
  const li = e.target.closest("li[data-st]"); if (tab !== "radio" || view || !li) return;
  const l = $("#list"); RBACK = { i: +li.dataset.st, off: li.offsetTop - l.scrollTop };
}, true);
async function flyToPlayer(src, from, logo) {
  if (libOpen) playerFrom = { tab, home: libFromHome, t: Date.now() };

  homeForced = false; openLib(false); route(); renderPlayer();
  if (logo && src) try { setArt(src, true); } catch (_) {}   // the player shows the new logo at once, not the one before
  if (!src || !from || from.width < 8) return;
  const pa = $("#p-art"); if (!pa) return;
  pa.style.visibility = "hidden";
  await raf2();
  const to = pa.getBoundingClientRect();
  const info = [...document.querySelectorAll("#player .p-info, #player .p-prog, #player .p-row")];
  info.forEach((x, i) => x.animate([{ opacity: 0, transform: "translateY(12px)" }, { opacity: 1, transform: "none" }], { duration: 380, delay: 120 + i * 60, easing: "cubic-bezier(.2,.75,.2,1)", fill: "backwards" }));
  flyCover(src, from, to, () => { pa.style.visibility = ""; }, getComputedStyle(pa).borderRadius);
  setTimeout(() => { pa.style.visibility = ""; }, 1200);
}
function goHome() {
  const from = libOpen || settingsOpen || screen !== "home";
  homeForced = true; settingsOpen = false; findClose(); openLib(false); route(); renderHomeHints();
  if (from && !still0()) fadeIn($("#home"), 320);
}
$$("[data-open=home]").forEach((b) => b.onclick = goHome);
$("#ih-now").onclick = () => chipToPlayer("ih");
$("#ih-power").onclick = () => $("#h-power").click();
$("#ih-wifi").onclick = () => openSettings("wifi");
function ihBtPaint() { $("#ih-bt").classList.toggle("off", (CFG.services || {}).bluetooth === false); }
$("#ih-bt").onclick = async () => {        // one touch: Bluetooth on / off
  const on = (CFG.services || {}).bluetooth === false;
  CFG.services = Object.assign({}, CFG.services, { bluetooth: on }); ihBtPaint();
  toast(t(on ? "Bluetooth on" : "Bluetooth off"));
  try { await post("api/services", { key: "bluetooth", on }); } catch (e) { CFG.services.bluetooth = !on; ihBtPaint(); toast(e.message); }
};
/* big volume slider in the middle of the screen (icon home) */
let hvolHide, hvolPrev = 30;
function hvolUI(v) {
  $("#hfill").style.width = v + "%"; $("#hknob").style.left = v + "%"; $("#hval").textContent = v;
  $("#hvol-mute").innerHTML = ic(v === 0 ? "mute" : "vol");
}
function showHVol(on) {
  $("#hvol").classList.toggle("on", on);
  clearTimeout(hvolHide);
  if (on) { hvolUI(Math.max(0, S.volume | 0)); hvolHide = setTimeout(() => showHVol(false), 4000); }
}
$("#ih-volb").onclick = (e) => { e.stopPropagation(); showHVol(!$("#hvol").classList.contains("on")); };
$("#hvol").addEventListener("pointerdown", (e) => { if (e.target.id === "hvol") showHVol(false); });
$("#hvol-mute").onclick = () => {
  const v = S.volume > 0 ? 0 : hvolPrev || 30;
  if (S.volume > 0) hvolPrev = S.volume;
  hvolUI(v); cmd("volume", v); showHVol(true);
};
(() => {
  const tr = $("#htrack"); let drag = false;
  const at = (e) => {
    const r = tr.getBoundingClientRect();
    const v = Math.round(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * 100);
    hvolUI(v); sendVol(v); clearTimeout(hvolHide); hvolHide = setTimeout(() => showHVol(false), 4000);
  };
  tr.addEventListener("pointerdown", (e) => { drag = true; tr.setPointerCapture(e.pointerId); at(e); });
  tr.addEventListener("pointermove", (e) => drag && at(e));
  tr.addEventListener("pointerup", () => (drag = false));
  tr.addEventListener("pointercancel", () => (drag = false));
})();
/* icon home: page dots follow the swipe */
let _ihDotsLast = null, _ihDotsTicking = false;
// how many icons make a page: 4, with the cards on a big wide screen 5
const ihPer = (r) => (r && r.id === "ih-row" && innerWidth >= 1200 && innerWidth / innerHeight >= 1.7 ? 5 : 4);
const IC_TILES = ["music", "radio", "artists", "lists", "settings", "cd", "phono", "airplay", "upnp", "bluetooth"], IC_PIC = {};
// per colour: d = dark writing, t = colour of the name, b = the thin edge (one for all cards, or one per card in the order above)
const IC_LOOK = { gold: { t: "#f5dfa4", b: "rgba(233,196,106,.45)" }, graphite: { t: "#f2f3f5", b: "rgba(255,255,255,.12)" } };
const icColour = () => { const v = (CFG.display || {}).ih_style; return IS_OPTS.some((o) => o[0] === v) ? v : "colour"; };
function ihCards() {
  const r = $("#ih-row"), c = icColour(), L = IC_LOOK[c] || {};
  $("#ih").style.setProperty("--ihn", ihPer(r));
  if (r.dataset.look !== c) {
    r.dataset.look = c;
    IC_TILES.forEach((k) => {
      const e = r.querySelector(`[data-tile="${k}"]`); if (!e) return;
      e.querySelector(".ih-ic").style.backgroundImage = `url("${IC_PIC[k] || "cards"}/${c}/${k}.webp?v=532")`;
      e.style.setProperty("--ict", L.t || "#fff");
      e.style.setProperty("--icb", L.b || "transparent");
    });
  }
  _ihDotsLast = null; try { ihDots(); } catch (_) {}
}
function ihDots() {
  const r = $("#ih-row"), K = ihPer(r), aps = [...r.querySelectorAll(".ih-ap")].filter((x) => x.offsetParent !== null);   // hidden tiles (phono without USB input) don't count
  // every 4th SHOWN icon starts a page (snap point) – counting hidden ones too (phono) left the last page without one,
  // so a swipe sprang back
  r.querySelectorAll(".ih-ap").forEach((x) => x.classList.toggle("pg", aps.indexOf(x) >= 0 && aps.indexOf(x) % K === 0));
  let n, cur;
  if (!document.documentElement.classList.contains("L-portrait") && aps.length) {   // pages of 4 icons
    n = Math.ceil(aps.length / K);
    const step = aps[K] ? aps[K].offsetLeft - aps[0].offsetLeft : r.clientWidth;
    cur = Math.min(n - 1, Math.round(r.scrollLeft / Math.max(1, step)));
  } else {
    n = Math.max(1, Math.round(r.scrollWidth / Math.max(1, r.clientWidth) + .3));
    cur = Math.min(n - 1, Math.round(r.scrollLeft / Math.max(1, r.scrollWidth - r.clientWidth) * (n - 1)) || 0);
  }
  const key = n + ":" + cur;
  if (key === _ihDotsLast) return;                 // no visible change: skip the DOM write (less jank while dragging)
  _ihDotsLast = key;
  $("#ih-dots").innerHTML = n > 1 ? Array.from({ length: n }, (_, i) => `<i class="${i === cur ? "on" : ""}"></i>`).join("") : "";
}
$("#ih-row").addEventListener("scroll", () => {
  if (_ihDotsTicking) return;
  _ihDotsTicking = true;
  requestAnimationFrame(() => { _ihDotsTicking = false; ihDots(); });
}, { passive: true });
addEventListener("resize", () => { _ihDotsLast = null; ihDots(); });
/* drag with a finger or the mouse; a drag is not a tap.
   the same for every row of icon pages (also the settings groups), and the mouse wheel turns the page on a PC */
function dragRow(r) {
  if (!r || r.dataset.drag) return;
  r.dataset.drag = "1";
  let x0 = null, s0 = 0, moved = false, wheelT = 0;
  // turn pages by the icons themselves (4 per page on the wide screens), not by the row width –
  // the row width and the icon step differ, and scroll snapping pulled the row back to the same page on a PC
  const items = () => [...r.children].filter((x) => x.offsetParent !== null && x.classList.contains("ih-ap"));
  const per = () => { const it = items(); if (it.length < 2) return 1;
    if (!document.documentElement.classList.contains("L-portrait")) return ihPer(r);
    const st = it[1].offsetLeft - it[0].offsetLeft; return Math.max(1, Math.floor((r.clientWidth + 4) / Math.max(1, st))); };
  const pos = (i) => { const it = items(); return it.length ? it[Math.min(it.length - 1, i)].offsetLeft - it[0].offsetLeft : 0; };
  const curIdx = () => { const it = items(); if (it.length < 2) return 0; const st = it[1].offsetLeft - it[0].offsetLeft; return Math.round(r.scrollLeft / Math.max(1, st)); };
  const goPage = (pg) => { const k = per(), n = Math.max(1, Math.ceil(items().length / k)); pg = Math.max(0, Math.min(n - 1, pg));
    r.scrollTo({ left: Math.min(r.scrollWidth - r.clientWidth, pos(pg * k)), behavior: "smooth" }); };
  const page = (dir) => { const k = per(); goPage(Math.round(curIdx() / k) + dir); };
  r._goPage = goPage;
  r.addEventListener("dragstart", (e) => e.preventDefault());
  r.addEventListener("pointerdown", (e) => { if (e.pointerType === "touch" || e.button !== 0) return; x0 = e.clientX; s0 = r.scrollLeft; moved = false; });
  addEventListener("pointermove", (e) => { if (x0 == null) return; const dx = e.clientX - x0; if (Math.abs(dx) > 6) { moved = true; r.style.scrollSnapType = "none"; r.scrollLeft = s0 - dx; } });
  addEventListener("pointerup", (e) => {
    if (x0 == null) return;
    const dx = e.clientX - x0; x0 = null;
    if (moved) { swallowClick = Date.now() + 300; r.scrollLeft = s0; if (Math.abs(dx) > 30) page(dx < 0 ? 1 : -1); else page(0); }
    setTimeout(() => { r.style.scrollSnapType = ""; }, 450);
  });
  r.addEventListener("wheel", (e) => {
    if (r.scrollWidth <= r.clientWidth + 4) return;
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    if (Math.abs(d) < 4) return;
    e.preventDefault();
    if (Date.now() - wheelT < 450) return;
    wheelT = Date.now(); page(d > 0 ? 1 : -1);
  }, { passive: false });
  // on a computer: arrows at the sides; the page dots can be clicked too
  const host = r.parentElement;
  if (host && !host.querySelector(":scope > .ih-arr")) {
    [-1, 1].forEach((dir) => { const b = document.createElement("button"); b.className = "ih-arr " + (dir < 0 ? "l" : "r");
      b.setAttribute("aria-label", dir < 0 ? "Previous page" : "Next page");
      b.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="${dir < 0 ? "M15 5l-7 7 7 7" : "M9 5l7 7-7 7"}"/></svg>`;
      b.onclick = (e) => { e.stopPropagation(); page(dir); }; host.appendChild(b); });
    const arr = () => { const k = per(), n = Math.max(1, Math.ceil(items().length / k)), pg = Math.round(curIdx() / k);
      host.querySelectorAll(":scope > .ih-arr").forEach((b) => b.classList.toggle("off", n <= 1 || (b.classList.contains("l") ? pg <= 0 : pg >= n - 1))); };
    r.addEventListener("scroll", () => requestAnimationFrame(arr), { passive: true }); addEventListener("resize", arr); setTimeout(arr, 300); r._arr = arr;
    const dots = host.querySelector(":scope > .ih-dots");
    if (dots) dots.addEventListener("click", (e) => { const i = [...dots.children].indexOf(e.target); if (i >= 0) { e.stopPropagation(); goPage(i); } });
  }
}
dragRow($("#ih-row"));
let ihNet = { t: 0 };
async function paintIconHome() {
  if (!document.documentElement.classList.contains("HS-icons")) return;
  const d = new Date(), h12 = CFG.clock && CFG.clock.clock_24h === false;
  $("#ih-time").textContent = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: h12 });
  { const v = S.volume >= 0 ? S.volume : 0, lv = v <= 0 ? 0 : v < 34 ? 1 : v < 67 ? 2 : 3;   // speaker with up to 3 waves, like the Windows 11 one
    $("#ih-vol").innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 9.5h3l4.5-3.8v12.6l-4.5-3.8h-3z"/>${[["M14.3 9.6a3.5 3.5 0 0 1 0 4.8"], ["M16.9 7.4a7 7 0 0 1 0 9.2"], ["M19.5 5.2a10.4 10.4 0 0 1 0 13.6"]].map((w, i) => `<path class="w${i < lv ? " on" : ""}" d="${w[0]}"/>`).join("")}${lv === 0 ? '<path d="M15 9.5l5 5M20 9.5l-5 5"/>' : ""}</svg>`; }
  $("#ih-wx").innerHTML = wNow ? `<span class="ih-wxi">${wNow.ico || W_SVG[wNow.icn] || ""}</span><b>${wNow.t}°</b><span>${esc(wNow.desc || "")}</span>` : "";
  paintNowChip("ih");
  if (Date.now() - ihNet.t > (ihNet.ok ? 60000 : 10000)) {   // not connected yet: look again every 10 s
    ihNet.t = Date.now();
    try {
      const w = await api("api/wifi/status"), b = $("#ih-wifi");
      ihNet.ok = !!(w.ethernet || w.ssid || (w.connected && !w.hotspot));
      b.classList.toggle("off", !ihNet.ok);
      const want = w.ethernet ? "lan" : "wifi";            // on a network cable: a cable icon instead of Wi-Fi
      if (b.dataset.icon !== want) { b.dataset.icon = want; b.innerHTML = ic(want); b.setAttribute("aria-label", w.ethernet ? "Network (cable)" : "Wi-Fi settings"); }
      ihWifiPaint(w); ihOff();
    } catch (_) {}
    ihBtPaint();
  }
  ihDots();
}
setInterval(paintIconHome, 5000);
$("#h-now").onclick = () => chipToPlayer("h");
$("#l-now").onclick = () => chipToPlayer("l");
$$(".tile, .ih-ap").forEach((t) => t.onclick = () => {
  const k = t.dataset.tile, name = CFG.device_name || "this player";
  if (k === "radio") return openLib(true, "radio");
  if (k === "music") return openLib(true, "albums");
  if (k === "lists") return openLib(true, "lists");
  if (k === "artists") return openLib(true, "artists");
  if (k === "queue") return openLib(true, "queue");
  if (k === "settings") return openSettings();
  if (k === "upnp" || k === "airplay" || k === "bluetooth") return srcPanel(k);
  if (k === "cd") { view = null; return openLib(true, "cd"); }
  if (k === "phono" || k === "aux") return lineIn(k);
});

/* AirPlay, Tidal · Qobuz and Bluetooth: a small window with a switch, what is going on, and (Bluetooth) the known phones */
const SRCP = {
  airplay: ["AirPlay 2", "iPhone · iPad · Mac", ["Open Control Center on your iPhone.", "Tap the AirPlay sign on the music card.", "Pick the player:"]],
  upnp: ["Tidal · Qobuz", "mConnect · BubbleUPnP", ["Open mConnect or BubbleUPnP on your phone.", "Sign in to Tidal or Qobuz there.", "Pick the player:"]],
  bluetooth: ["Bluetooth", "Any Bluetooth device", ["Open the Bluetooth settings on your device.", "Pick the player:"]] };
let SPN = null;
function srcPanel(k) {
  srcPanelClose();
  const d = document.createElement("div"); d.className = "cbox spn-b"; d.dataset.k = k;
  const pic = `url("${IC_PIC[k] || "cards"}/${icColour()}/${k}.webp?v=532")`;
  d.innerHTML = `<div class="cbox-in spn" role="dialog" aria-modal="true" aria-label="${esc(t(SRCP[k][0]))}">
    <span class="spn-pic" style='background-image:${pic}'></span>
    <div class="spn-m"><div class="spn-h"><span><b>${esc(t(SRCP[k][0]))}</b><small>${esc(SRCP[k][1])}</small></span><button class="toggle" id="spn-t" aria-label="${esc(t(SRCP[k][0]))}"></button><button class="icon spn-x" aria-label="Close">${ic("close")}</button></div>
    <div class="spn-s" id="spn-s"></div><div class="spn-c" id="spn-c"></div></div></div>`;
  document.body.appendChild(d); requestAnimationFrame(() => d.classList.add("on"));
  d.onclick = (e) => { if (e.target === d || e.target.closest(".spn-x")) srcPanelClose(); };
  SPN = { k, el: d, dev: null, key: "" };
  $("#spn-t").onclick = async () => {
    const on = (CFG.services || {})[k] === false;
    CFG.services = Object.assign({}, CFG.services, { [k]: on }); SPN.key = ""; srcPanelPaint(); try { ihBtPaint(); ihOff(); } catch (_) {}
    try { await post("api/services", { key: k, on }); } catch (e) { CFG.services[k] = !on; toast(e.message); }
    srcPanelLoad();
  };
  srcPanelPaint(); srcPanelLoad();
  SPN.tm = setInterval(() => { srcPanelPaint(); if (k === "bluetooth") srcPanelLoad(); }, 3000);
}
function srcPanelClose() { if (!SPN) return; const p = SPN; SPN = null; clearInterval(p.tm); p.el.classList.remove("on"); setTimeout(() => p.el.remove(), 220); }
async function srcPanelLoad() {
  if (!SPN || SPN.k !== "bluetooth" || (CFG.services || {}).bluetooth === false) return;
  try { const v = await api("api/bt/devices"); if (SPN) { SPN.dev = v; srcPanelPaint(); } } catch (_) {}
}
function srcPanelPaint() {
  if (!SPN) return;
  const k = SPN.k, on = (CFG.services || {})[k] !== false, name = CFG.device_name || "One Audio Player", here = S.source === k && S.state === "play", dev = SPN.dev || [];
  const con = k === "bluetooth" ? (dev.find((x) => x.connected) || {}).name || S.bt_connected || "" : "";
  const key = JSON.stringify([on, name, here, S.title, S.artist, dev, con, I18N.lang]); if (key === SPN.key) return; SPN.key = key;
  $("#spn-t").classList.toggle("on", on); $("#spn-t").setAttribute("aria-pressed", on); SPN.el.classList.toggle("is-off", !on);
  $("#spn-s").innerHTML = !on ? `<i class="dot"></i><span>${esc(t("Off"))}</span>`
    : here ? `<i class="dot on"></i><span>${esc(t("Playing"))}: ${esc([S.title, S.artist].filter(Boolean).join(" – ") || con)}</span><button class="pill" id="spn-go">${esc(t("Open player"))}</button>`
    : con ? `<i class="dot on"></i><span>${esc(t("Connected"))}: ${esc(con)}</span>` : `<i class="dot on"></i><span>${esc(t("Ready"))}</span>`;
  const steps = `<ol class="spn-o">${SRCP[k][2].map((x, i, a) => `<li>${esc(t(x))}${i === a.length - 1 ? ` <b>${esc(name)}</b>` : ""}</li>`).join("")}</ol>`;
  $("#spn-c").innerHTML = !on ? `<p class="spn-n">${esc(t("Switch it on to play from your device."))}</p>`
    : k === "bluetooth" && dev.length ? `<div class="spn-l"><small>${esc(t("Known devices"))}</small>${dev.map((x, i) => `<div class="spn-d"><span>${esc(x.name)}<small>${esc(t(x.connected ? "Connected" : "Not connected"))}</small></span><button class="pill" data-bt="${i}" data-a="${x.connected ? "disconnect" : "connect"}">${esc(t(x.connected ? "Disconnect" : "Connect"))}</button><button class="icon" data-bt="${i}" data-a="remove" aria-label="Forget">${ic("trash")}</button></div>`).join("")}</div><p class="spn-n">${esc(t("New device: open Bluetooth there and pick"))} <b>${esc(name)}</b></p>` : steps;
  const go = $("#spn-go"); if (go) go.onclick = () => { srcPanelClose(); homeForced = false; route(); };
  $$("[data-bt]", SPN.el).forEach((b) => b.onclick = async () => {
    const x = dev[+b.dataset.bt], a = b.dataset.a;
    if (a === "remove" && !(await confirmBox(t("Forget this device?") + " " + x.name, "Forget", true))) return;
    b.disabled = true; try { await post("api/bt/device", { mac: x.mac, action: a }); } catch (e) { toast(e.message); } if (SPN) SPN.key = ""; srcPanelLoad();
  });
}
/* the three cards are dimmed and say "Off" while they are switched off */
function ihOff() { const v = CFG.services || {}; for (const k of ["airplay", "upnp", "bluetooth"]) $$(`[data-tile="${k}"]`).forEach((e) => { e.classList.toggle("svc-off", v[k] === false); e.dataset.off = t("Off"); }); }
/* the Wi-Fi sign: as many arcs are bright as the network is strong */
function ihWifiPaint(w) {
  const b = $("#ih-wifi"), s = w.signal, n = s == null || s >= 75 ? 3 : s >= 50 ? 2 : 1;
  b.dataset.lv = w.ethernet ? "" : n;
}

/* turntable / AUX through a USB input (Behringer UFO202) */
async function lineIn(kind) {
  if (!S.linein) return toast(t("Plug the UFO202 (USB input) into the player first."));
  try {
    await post("api/linein", { kind });
    toast(t(kind === "phono" ? "Turntable – set the UFO202 switch to PHONO" : "AUX – set the UFO202 switch to LINE"));
    homeForced = false; openLib(false); route(); renderPlayer();
  } catch (e) { toast(e.message); }
}

/* ============================================================ library */
const libGrid = true;            // cover grid only, the list view is gone
function applyLibMode() {
  const h = document.documentElement, gridable = view ? !["album", "playlist"].includes(view.type) && !PLUG.some((p) => p.page(view)) : tab !== "queue" && !(plugOf(tab) || {}).rows;
  h.classList.toggle("lib-full", libOpen);          // the library is always full screen (no side panel)
  h.classList.toggle("lib-grid", libOpen && libGrid && gridable);
  h.classList.toggle("lib-root", !view);
  const b = $("#lib-mode");
  if (b) b.hidden = true;
  if (window.applyGridSoon) window.applyGridSoon();
}
/* library grid: Large 4×1, Normal 5×2, Small 8×3 – the covers are sized so that exactly that many fit */
function applyGrid() {
  const l = $("#list"); if (!l) return;
  const on = document.documentElement.classList.contains("lib-grid") && innerWidth >= 760 && innerHeight >= 380;   // also 5" (800×480) screens
  if (!on) { l.classList.remove("gsz"); return; }
  const [n, r] = { l: [4, 1], n: [5, 2], s: [8, 3] }[(CFG.display || {}).grid] || [4, 1];
  const cs = getComputedStyle(l), px = (v) => parseFloat(v) || 0;
  const w = l.clientWidth - px(cs.paddingLeft) - px(cs.paddingRight), h = l.clientHeight - px(cs.paddingTop) - px(cs.paddingBottom);
  if (w < 200 || h < 100) return;
  const gx = px(cs.columnGap), gy = px(cs.rowGap), tx = l.querySelector("li:not(.nf) .tx");
  const text = tx ? tx.offsetHeight + 10 : 56;
  const sz = Math.floor(Math.max(innerWidth < 1000 ? 80 : 60, Math.min((w - gx * (n - 1)) / n, (h - gy * (r - 1)) / r - text)));
  l.style.setProperty("--gn", n); l.style.setProperty("--gs", sz + "px"); l.classList.add("gsz");
}
{ let gq = 0; const q = () => { cancelAnimationFrame(gq); gq = requestAnimationFrame(applyGrid); };
  new MutationObserver(q).observe($("#list"), { childList: true }); addEventListener("resize", q); window.applyGridSoon = q; }
let tab = "radio", view = null, ALBUMS = null, STATIONS = null, rootScroll = 0;
let libFromHome = false;   // where the library was opened from – "back" goes there
/* from the player into the list the list slides in, but back / home / refresh stay where they are:
   a still copy of the player's buttons covers the way until the list's own (same place) have arrived */
let navHoldT = 0;
function navHold() {
  const n = $("#p-nav"), H = document.documentElement, P = $("#player");
  if (!n || !P || P.hidden) return;
  const bs = $$("button", n).filter((b) => b.getClientRects().length); if (!bs.length) return;
  $$(".nav-hold").forEach((x) => x.remove());
  const box = document.createElement("div"); box.className = "nav-hold"; box.setAttribute("aria-hidden", "true");
  for (const b of bs) {
    const r = b.getBoundingClientRect(), c = b.cloneNode(true), g = getComputedStyle(b), i = $(".ic", b), k = $(".ic", c);
    c.removeAttribute("id"); c.removeAttribute("data-open"); c.tabIndex = -1;
    c.style.cssText = `position:absolute;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;min-width:0;min-height:0;margin:0;color:${g.color};filter:${g.filter};opacity:${g.opacity}`;
    if (i && k) { const q = getComputedStyle(i); k.style.width = q.width; k.style.height = q.height; }
    box.appendChild(c);
  }
  document.body.appendChild(box); H.classList.add("nav-held");
  clearTimeout(navHoldT);
  const t0 = Date.now(), off = () => {          // a slow player may start the slide late: wait until the list really stands
    const m = libOpen && $("#lib").getBoundingClientRect().right - innerWidth > 1;
    if (m && Date.now() - t0 < 2000) { navHoldT = setTimeout(off, 40); return; }
    H.classList.remove("nav-held"); $$(".nav-hold").forEach((x) => x.remove());
  };
  navHoldT = setTimeout(off, 480);
}
function openLib(on, t) {
  try { if (libOpen) rootSave(true); } catch (e) {}
  if (on && !libOpen) { const h = $("#home"); libFromHome = !!(h && !h.hidden && h.getClientRects().length); }
  if (on && !libOpen) navHold();
  libOpen = on;
  document.documentElement.classList.toggle("lib-open", on);
  showVol(false);
  if (t) { findClose(); tab = t; view = null; $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t)); }
  let done = Promise.resolve();
  if (on) { const fresh = !!t; if (fresh) $("#list").style.opacity = "0"; done = renderList(true).then(() => fresh && listIn(), () => { $("#list").style.opacity = ""; }); paintNowChip("l"); } else applyLibMode();
  lastTitleKey = ""; setTimeout(renderPlayer, 470); renderPlayer();
  return done;      // resolves once the list is drawn
}
$$("[data-open=lib]").forEach((b) => b.onclick = () => openLib(!libOpen));
$("#lib-close").onclick = () => openLib(false);
$("#lib-hide").onclick = () => openLib(false);
$("#lib-scan").onclick = async () => {      // new USB stick / new files: re-read the music folders
  const b = $("#lib-scan"); if (b.classList.contains("spin")) return;
  b.classList.add("spin"); toast(t("Updating the library…"));
  try { await post("api/library/update"); } catch (e) { b.classList.remove("spin"); return toast(e.message); }
  ALBUMS = null;
  setTimeout(() => { ALBUMS = null; if (libOpen) renderList(true); }, 5000);
  setTimeout(() => { ALBUMS = null; b.classList.remove("spin"); if (libOpen) renderList(true); toast(t("Library updated")); }, 12000);
};

$("#p-art").addEventListener("click", (e) => { if (libOpen) { e.stopPropagation(); openLib(false); } });
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  rootSave(true); findClose(); tab = b.dataset.tab; view = null;
  $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
  $("#list").scrollTop = 0; renderList(true);
});
// also the way out of the library, always next to Home
// out of the library it goes one step back – to the home screen it was opened from, not to the player
// always the same order – album → its list → the home screen (never back to the player)
$("#lib-back").onclick = () => view ? $("#crumb-back").click() : findOn ? findClose(true) : goHome();
$("#crumb-back").onclick = async () => {
  // back from an album the cover shrinks into its tile again
  const pl = view && PLUG.find((p) => p.page(view)), tdv = pl ? await pl.tile(view) : null;
  const was = view && (view.type === "album" || tdv) ? (view.a || {}) : null, art = was && $("#list .alb-hero .ah-art");
  const im = art && art.querySelector("img"), from = art && art.getBoundingClientRect(), src = im && im.complete && im.naturalWidth ? im.currentSrc : "";
  const L = $("#list"), hide = !!(was && src && from.width > 10 && !still0());
  if (!hide) { if (flying) flying.remove(); L.style.opacity = ""; view = view ? view.parent : null; await renderList(true); if (view) L.scrollTop = view.scroll || 0; return; }
  // the cover is laid over the page and stays; the page fades out under it, the grid is drawn out of sight, then the cover flies into its tile
  const f = flyPin(src, from, getComputedStyle(art).borderRadius); await drawn(src); await raf2();
  const bg = $("#ah-bg"), out = [fadeOut(L), fadeOut(bg)].filter(Boolean);
  await Promise.race([Promise.all(out.map((x) => x.finished.catch(() => {}))), pause(260)]);
  L.style.opacity = "0"; const guard = setTimeout(() => { L.style.opacity = ""; }, 1800);   // never left hidden
  try { view = view ? view.parent : null; await renderList(true); if (view) L.scrollTop = view.scroll || 0; }
  finally { out.forEach((x) => x.cancel()); }
  await raf2(); await shown(220); await raf2();
  const li = tdv ? [...$$("#list li[data-" + tdv.k + "]")].find((x) => x.dataset[tdv.k] === tdv.id)
    : [...$$("#list li[data-album]")].find((x) => { const a = ALBUMS && ALBUMS[+x.dataset.album]; return a && a.file === was.file && a.album === was.album; });
  const th = li && li.querySelector(".th"), to = th && th.getBoundingClientRect();
  clearTimeout(guard); L.style.opacity = "";
  if (!th || !f.isConnected || to.width < 10 || to.bottom < 0 || to.top > innerHeight) { fadeIn(L); const o = fadeOut(f, 260); if (o) o.onfinish = () => f.remove(); return; }
  th.style.visibility = "hidden"; fadeIn(L, 460, 60);
  flyTo(f, from, to, () => { th.style.visibility = ""; }, getComputedStyle(th).borderRadius);
};
// every list (Albums, Artists, Radio …) remembers where it was scrolled to – back from an album,
// from the player or from another tab it opens at the same tile again (by tile, not by pixels, because the
// grid tiles are drawn lazily and their heights are only guessed until they are seen)
const rootPos = {}; let listBusy = 0;
function rootSave(now) {
  if (libQ || view || !libOpen || (!now && Date.now() - listBusy < 600) || !$("#list").offsetParent) return;
  // by layout position (offsetTop), not by what is on screen – a tile still pressed in or fading in
  // (moved by an animation) gave a wrong spot, and the list jumped a few millimetres when it came back
  const l = $("#list"), lis = l.children, y = (li) => li.offsetTop - (lis[0] ? lis[0].offsetTop : 0);
  if (!lis.length || l.scrollTop < 2) { rootPos[tab] = null; return; }
  let i = 0; for (; i < lis.length; i++) if (y(lis[i]) + lis[i].offsetHeight > l.scrollTop + 1) break;
  if (i < lis.length) rootPos[tab] = { i, off: y(lis[i]) - l.scrollTop };
}
function rootRestore() {
  const p = rootPos[tab], l = $("#list"); if (libQ || view || !p) return;
  listBusy = Date.now(); l.classList.add("cv-all");
  const go = () => { const li = l.children[p.i], f = l.children[0]; if (li && f) l.scrollTop = li.offsetTop - f.offsetTop - p.off; };
  go(); requestAnimationFrame(() => { go(); requestAnimationFrame(go); });
  // take the "draw everything" class off FIRST and then put the list in place, in the same frame –
  // the other way round the tiles jumped a few millimetres half a second after coming back
  const v0 = view, t0 = tab;
  setTimeout(() => {
    if (view !== v0 || tab !== t0) { l.classList.remove("cv-all"); return; }
    const f = l.children[0], y = (li) => li.offsetTop - f.offsetTop; let i = 0;
    if (!f) return l.classList.remove("cv-all");
    while (i < l.children.length - 1 && y(l.children[i]) + l.children[i].offsetHeight <= l.scrollTop + 1) i++;
    const off = y(l.children[i]) - l.scrollTop, top = l.scrollTop < 2;
    l.classList.remove("cv-all"); if (!top) l.scrollTop = y(l.children[i]) - off; listBusy = Date.now();
  }, 1700);
}
$("#list").addEventListener("scroll", () => requestAnimationFrame(rootSave), { passive: true });
{ const rl0 = renderList; renderList = async (...a) => { const root = !view; if (root) listBusy = Date.now(); const r = await rl0(...a); findPaint(); if (root && !view) rootRestore(); return r; }; }
/* the magnifier at the top left of My music and Radio: only the matching tiles stay, while you type.
   Several words in any order, upper case and accents do not matter. The three buttons on the right never move. */
let libQ = "", findOn = false;
const findKey = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/ß/g, "ss").replace(/ø/g, "o").replace(/ł/g, "l").replace(/æ/g, "ae");
const findable = () => !view && (tab === "albums" || tab === "radio");
function findPaint() {
  const ok = findable(), l = $("#list"), on = ok && findOn;
  $("#lib-find").hidden = !ok || on; $("#lib-q").hidden = !on; $("#lib").classList.toggle("finding", on);
  $$(".find-no", l).forEach((x) => x.remove());
  if (!ok) return;
  const i = $("#lib-qi"), ph = t(tab === "radio" ? "Search my stations" : "Search album or artist");
  if (i.placeholder !== ph) { i.placeholder = ph; i.setAttribute("aria-label", ph); }
  const w = on ? findKey(libQ).split(/\s+/).filter(Boolean) : [], lis = $$("#list > li[data-album], #list > li[data-st]"); let n = 0;
  for (const li of lis) {
    const a = li.dataset.st !== undefined ? (STATIONS || [])[+li.dataset.st] : (ALBUMS || [])[+li.dataset.album];
    const k = w.length && a ? findKey(li.dataset.st !== undefined ? [a.name, a.genre, a.country].join(" ") : [a.album, a.artist, a.year].join(" ")) : "";
    const hit = w.every((x) => k.includes(x)); li.classList.toggle("nf", !hit); if (hit) n++;
  }
  $("#lib-qn").textContent = w.length ? n : "";
  if (w.length && !n) l.insertAdjacentHTML("beforeend", `<li class="empty find-no">${esc(t("Nothing found."))}${tab === "radio" ? `<br><button class="pill" id="find-net">${ic("globe")}${esc(t("Search on the internet"))}</button>` : ""}</li>`);
  if (window.applyGridSoon) window.applyGridSoon();
}
function findClose(back) {
  if (!findOn && !libQ) return;
  findOn = false; libQ = ""; $("#lib-qi").value = ""; oskHide(); $("#lib-qi").blur(); findPaint(); if (back) { $("#list").scrollTop = 0; rootRestore(); }
}
$("#lib-find").onclick = () => { rootSave(true); findOn = true; findPaint(); $("#lib-qi").focus(); };
$("#lib-qx").onclick = () => findClose(true);
$("#lib-qi").addEventListener("input", (e) => { libQ = e.target.value.trim(); $("#list").scrollTop = 0; findPaint(); });
$("#lib-qi").addEventListener("keydown", (e) => { if (e.key === "Enter") { oskHide(); e.target.blur(); } else if (e.key === "Escape") findClose(true); });
$("#list").addEventListener("click", (e) => {      // no such station here: look for it on radio-browser.info (Settings → Radio stations)
  if (!e.target.closest("#find-net")) return; e.stopPropagation();
  window._rQ = libQ; window._rTab = "add"; try { localStorage.setItem("uw-rcc", ""); } catch (_) {} findClose(); openSettings("radio");
}, true);
$("#crumb-play").onclick = () => view && view.type === "album" && playAlbum(view.a, 0);

/* the size a cover is fetched at: as many real pixels as its tile shows on this screen (phones have 2–3× pixels) */
const PX = (css) => Math.min(1600, Math.ceil(css * (devicePixelRatio || 1) / 100) * 100);
const gridPx = () => PX(Math.max(innerWidth / 4.5, 300));
// countries for the radio search – names in the screen's language, the player's own country first
const R_CC = ["HU", "DE", "AT", "CH", "GB", "US", "FR", "IT", "ES", "NL", "BE", "PL", "CZ", "SK", "RO", "HR", "RS", "SI", "SE", "NO", "DK", "FI", "IE", "PT", "GR", "TR", "CA", "AU", "BR", "MX", "JP"];
function rCountries() {
  let saved = ""; try { saved = localStorage.getItem("uw-rcc") || ""; } catch (_) {}
  let dn = null; try { dn = new Intl.DisplayNames([I18N.loc || "en"], { type: "region" }); } catch (_) {}
  const nm = (c) => (dn && dn.of(c)) || c;
  const list = R_CC.slice().sort((a, b) => nm(a).localeCompare(nm(b)));
  return `<option value="">${esc(t("All countries"))}</option>` + list.map((c) => `<option value="${c}"${c === saved ? " selected" : ""}>${esc(nm(c))}</option>`).join("");
}
const coverURL = (f, v, sz) => "api/cover?file=" + encodeURIComponent(f) + (v ? "&v=" + v : "") + (sz ? "&s=" + sz : "") + "&r=2"; // r=2: bigger covers, not the cached small ones
const thumb = (url, icon) => `<div class="th">${ic(icon)}${url ? `<img loading="lazy" decoding="async" src="${url}" onerror="this.remove()">` : ""}</div>`;

// a soft way in to the album page – the cover grows out of the tapped tile, the songs fade in one after another
let albFrom = null;
// step 1, with the new page already loaded but the old one still standing: the cover is laid over its tile, the rest fades out
async function albLeave() {
  const fr = albFrom, L = $("#list"), seq = renderSeq;
  if (!fr || !fr.src || !fr.r || fr.r.width < 10 || still0() || !libOpen) return;
  fr.fly = flyPin(fr.src, fr.r, fr.rad); await raf2();
  const a = fadeOut(L); await Promise.race([a.finished.catch(() => {}), pause(260)]);
  if (seq !== renderSeq) { fr.fly.remove(); a.cancel(); L.style.opacity = ""; return; }     // "back" was tapped meanwhile
  L.style.opacity = "0"; a.cancel();
}
// step 2, the new page is in place but not shown yet: wait until its pictures are ready, then everything moves together
async function albAnim() {
  const fr = albFrom, L = $("#list"); albFrom = null;
  if (!fr || still0()) { L.style.opacity = ""; return; }   // only when an album is opened, not on every redraw
  const art = L.querySelector(".alb-hero .ah-art"), bg = $("#ah-bg"), seq = renderSeq;
  L.style.opacity = "0"; if (bg) bg.style.opacity = "0";
  const show = () => { L.style.opacity = ""; if (bg) bg.style.opacity = ""; };
  const guard = setTimeout(show, 1500);                   // never left hidden
  if (art && fr.src) art.style.background = `#111 url("${fr.src}") center/cover`;   // the small cover is already loaded: no empty frame while the big one comes
  await shown(350); await raf2();
  clearTimeout(guard); show();
  if (seq !== renderSeq) { if (fr.fly) fr.fly.remove(); return; }
  const rows = [...L.querySelectorAll("li[data-track], li.ah-head, li:not(.alb-hero)")].filter((x, i, a) => a.indexOf(x) === i).slice(0, 10), fly = art && fr.src && fr.r && fr.r.width > 10;
  rows.forEach((x, i) => fadeIn(x, 420, (fly ? 200 : 40) + i * 30));
  fadeIn(bg, 700, fly ? 160 : 0); fadeIn(L.querySelector(".ah-ov"), 380, fly ? 520 : 200); fadeIn(L.querySelector(".ah-vt"), 380, fly ? 420 : 200);
  if (!art) return;
  const to = art.getBoundingClientRect(), rad = getComputedStyle(art).borderRadius;
  if (fly && to.width > 10) {
    art.style.visibility = "hidden"; const done = () => { art.style.visibility = ""; };
    if (fr.fly && fr.fly.isConnected) flyTo(fr.fly, fr.r, to, done, rad); else flyCover(fr.src, fr.r, to, done, rad);
  } else fadeIn(art, 420);
}

// a cover flying from one place to another (album page → its tile on the way back, station tile → the player).
// Smooth on a Raspberry Pi: first the picture is put down exactly where the old one is and really drawn there, then it
// moves – and only "transform" is animated, which the graphics chip does alone (a changing corner radius made the
// browser draw every step itself, and that stuttered). It starts and stops gently instead of jumping off.
const MOVE = { duration: 560, easing: "cubic-bezier(.42,0,.16,1)" };
const still0 = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
let flying = null;
function flyPin(src, r, rad) {
  if (flying) flying.remove();
  const f = flying = document.createElement("div");
  f.style.cssText = `position:fixed;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;z-index:9999;pointer-events:none;` +
    `background:#111 url("${src}") center/cover;border-radius:${rad || "10px"};transform-origin:0 0;will-change:transform,opacity`;
  document.body.appendChild(f);
  setTimeout(() => f.remove(), 4000);                    // never left behind
  return f;
}
function flyTo(f, from, to, done, rTo) {
  Object.assign(f.style, { left: to.left + "px", top: to.top + "px", width: to.width + "px", height: to.height + "px", borderRadius: rTo || "10px" });
  const a = f.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})` }, { transform: "none" }],
    { ...MOVE, fill: "both" });
  const end = () => { done && done(); f.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, fill: "forwards" }).onfinish = () => f.remove(); };
  a.onfinish = end; a.oncancel = () => { f.remove(); done && done(); };
}
const pause = (ms) => new Promise((ok) => setTimeout(ok, ms));
const drawn = async (src, ms = 250) => { const i = new Image(); i.src = src; await Promise.race([i.decode().catch(() => {}), pause(ms)]); };
// the pictures that are on screen now, decoded – so none pops in during the movement
async function shown(ms = 300) {
  const l = $("#list"), r0 = l.getBoundingClientRect();
  const im = $$("img", l).filter((x) => { const r = x.getBoundingClientRect(); return r.width && r.bottom > r0.top && r.top < r0.bottom; });
  im.forEach((x) => { x.loading = "eager"; });
  await Promise.race([Promise.all(im.map((x) => x.decode().catch(() => {}))), pause(ms)]);
}
const fadeOut = (x, ms = 170) => x ? x.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, easing: "ease-out", fill: "forwards" }) : null;
const fadeIn = (x, ms = 420, delay = 0) => x && x.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms, delay, easing: "cubic-bezier(.3,0,.3,1)", fill: "backwards" });
async function flyCover(src, from, to, done, rTo) {
  if (!src || !from || !to || from.width < 8 || to.width < 8 || still0()) { done && done(); return; }
  const f = flyPin(src, from, rTo);
  await drawn(src); await raf2();
  if (!f.isConnected) { done && done(); return; }
  flyTo(f, from, to, done, rTo);
}
// opening Radio / My music / … from the home screen: the list fades in once its pictures are there
async function listIn() {
  const l = $("#list"); if (still0()) { l.style.opacity = ""; return; }
  l.style.opacity = "0"; const guard = setTimeout(() => { l.style.opacity = ""; }, 1200);
  await shown(300); await raf2();
  clearTimeout(guard); l.style.opacity = ""; fadeIn(l, 420);
}
const raf2 = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));

let renderSeq = 0, lastView = null;
const STALE = new Error("stale");
async function renderList(force, tries = 0) {
  // only the newest call may draw – a slow album page arriving after "back" drew the album into the grid
  const seq = ++renderSeq; let A = async (u) => { const r = await api(u); if (seq !== renderSeq) throw STALE; return r; };
  const ul = $("#list");
  // the new page is loaded FIRST, while the old one still stands. (The layout used to change before the songs had
  // arrived: for a tenth of a second the old tiles flashed up as a list.)
  const need = plugOf(tab) ? "" : view ? (view.type === "album" ? "api/album?" + new URLSearchParams({ album: view.a.album, artist: view.a.artist, dir: view.a.dir || "" })
    : view.type === "playlist" ? "api/playlist?" + new URLSearchParams({ name: view.name }) : ALBUMS ? "" : "api/albums")
    : tab === "radio" ? "api/stations" : tab === "albums" ? (force || !ALBUMS ? "api/albums" : "") : tab === "artists" ? (ALBUMS ? "" : "api/albums") : tab === "lists" ? "api/playlists" : tab === "queue" ? "api/queue" : "";
  let got; const have = A; A = async (u) => (u === need && got !== undefined ? got : have(u));
  try {
    if (need) got = await have(need);
    if (view && view.type === "album" && !plugOf(tab)) { await albLeave(); if (seq !== renderSeq) throw STALE; }
    ul.classList.remove("album");
    for (const p of PLUG) if (p.key !== tab) p.leave(ul);
    applyLibMode();
    $("#crumb").classList.toggle("on", !!view);
    $("#lib-back").hidden = false;   // the library is always full screen – the arrow next to Home always shows
    $("#crumb-play").style.display = "none";  // the album page has its own Play / Shuffle buttons
    if (view && view !== lastView) ul.scrollTop = 0;
    lastView = view;
    if (plugOf(tab)) { await plugOf(tab).render(ul, A); return; }
    if (view && view.type === "album") {
      $("#crumb-t").textContent = view.a.album;
      const tr = view.tracks = await A("api/album?" + new URLSearchParams({ album: view.a.album, artist: view.a.artist, dir: view.a.dir || "" }));
      const a = view.a, total = tr.reduce((n, t) => n + (+t.time || 0), 0);
      ul.classList.add("album");
      const meta = [a.year, tr.length + (tr.length === 1 ? " track" : " tracks"), total ? fmtT(total) : ""].filter(Boolean).map(esc).join(" · ");
      // wide screen: round buttons on the cover, the album name standing beside it, the title over the tracks
      ul.innerHTML = `<li class="alb-hero"><div class="ah-art">${ic("note")}<img src="${coverURL(a.file, a.cv, PX(Math.max(innerHeight, 500)))}" alt="" onerror="this.remove()">
        <div class="ah-ov"><button class="ah-rb" data-ah="play" aria-label="Play">${ic("play")}</button><button class="ah-rb" data-ah="shuffle" aria-label="Shuffle">${ic("shuffle")}</button><button class="ah-rb" data-ah="addall" aria-label="Add to a playlist">${ic("plus")}</button></div></div>
        <div class="ah-vt">${esc(a.album)}</div>
        <div class="ah-tx"><div class="ah-t">${esc(a.album)}${badge(a.q, "", a.file)}</div><div class="ah-a">${esc(a.artist || "")}</div>
        <div class="ah-m">${[a.year, tr.length + (tr.length === 1 ? " track" : " tracks"), total ? fmtT(total) : ""].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="ah-b"><button class="pill" data-ah="play">${ic("play")}<span>Play</span></button><button class="pill" data-ah="shuffle">${ic("shuffle")}Shuffle</button><button class="pill" data-ah="addall">${ic("plus")}Playlist</button></div></div></li>
        <li class="ah-head"><div class="ah-t">${esc(a.album)}${badge(a.q, "", a.file)}</div><div class="ah-hm">${[esc(a.artist || ""), meta].filter(Boolean).join(" · ")}</div></li>` + tr.map((t, i) => `<li data-track="${i}" class="${t.file === S.file ? "cur" : ""}"><span class="n">${esc(t.track || i + 1)}</span>${thumb(coverURL(a.file, a.cv, PX(120)), "note")}
        <div class="tx"><div class="a"><span class="tt">${esc(t.title)}</span></div><div class="b ab"><span class="tt">${esc(t.artist)}</span>${badge(t.q, "", t.file)}</div></div><span class="d">${t.time ? fmtT(t.time) : ""}</span><button class="addpl" data-add="${i}" aria-label="Add to a playlist">${ic("plus")}</button></li>`).join("") || '<li class="empty">No tracks.</li>';
      ahBack(coverURL(a.file, a.cv, PX(240))); ahSync(); albAnim();
      return;
    }
    if (view && view.type === "playlist") {
      $("#crumb-t").textContent = view.name;
      const tr = view.tracks = await A("api/playlist?" + new URLSearchParams({ name: view.name }));
      const total = tr.reduce((n, t) => n + (+t.time || 0), 0);
      ul.classList.add("album");
      ul.innerHTML = `<li class="alb-hero"><div class="ah-art">${ic("list")}${tr[0] ? `<img src="${coverURL(tr[0].file, 0, PX(Math.max(innerHeight, 500)))}" alt="" onerror="this.remove()">` : ""}
        <div class="ah-ov"><button class="ah-rb" data-ah="pl-play" aria-label="Play">${ic("play")}</button><button class="ah-rb" data-ah="pl-shuffle" aria-label="Shuffle">${ic("shuffle")}</button><button class="ah-rb" data-ah="pl-del" aria-label="Delete">${ic("trash")}</button></div></div>
        <div class="ah-tx"><div class="ah-t">${esc(view.name)}</div><div class="ah-a">Playlist</div>
        <div class="ah-m">${[tr.length + (tr.length === 1 ? " song" : " songs"), total ? fmtT(total) : ""].filter(Boolean).join(" · ")}</div>
        <div class="ah-b"><button class="pill" data-ah="pl-play">${ic("play")}<span>Play</span></button><button class="pill" data-ah="pl-shuffle">${ic("shuffle")}Shuffle</button><button class="pill" data-ah="pl-del">${ic("trash")}Delete</button></div></div></li>`
        + tr.map((t, i) => `<li data-pltrack="${i}" class="${t.file === S.file ? "cur" : ""}"><span class="n">${i + 1}</span>${thumb(coverURL(t.file, 0, PX(120)), "note")}
        <div class="tx"><div class="a"><span class="tt">${esc(t.title)}</span></div><div class="b ab"><span class="tt">${esc([t.artist, t.album].filter(Boolean).join(" · "))}</span>${badge(t.q, "", t.file)}</div></div><span class="d">${t.time ? fmtT(t.time) : ""}</span><button class="addpl rm" data-plrm="${t.pos}" aria-label="Remove from the playlist">${ic("close")}</button></li>`).join("")
        || '<li class="empty">No songs on a plugged-in drive.</li>';
      ahBack(tr[0] ? coverURL(tr[0].file, 0, PX(240)) : ""); ahSync();
      return;
    }
    if (view && view.type === "artist") {
      $("#crumb-t").textContent = view.artist;
      ALBUMS = ALBUMS || await A("api/albums");
      ul.innerHTML = ALBUMS.map((a, i) => [a, i]).filter(([a]) => a.artist === view.artist).map(([a, i]) => albumLi(a, i)).join("");
      return;
    }
    if (tab === "radio") {
      STATIONS = await A("api/stations");
      ul.innerHTML = STATIONS.length ? STATIONS.map((s, i) => `<li data-st="${i}" class="${S.station === s.id ? "cur" : ""}">${thumb(s.logo, "radio")}
        <div class="tx"><div class="a"><span class="tt">${esc(s.name)}</span>${s.hires === "hires" || s.hires === "cd" ? badge(s.hires) : ""}</div><div class="b">${esc([s.genre, s.country].filter(Boolean).join(" · ") || "Internet radio")}</div></div></li>`).join("")
        : `<li class="empty none-yet"><span>${esc(t("No stations yet."))}<br><button class="pill solid" id="find-net">${ic("plus")}${esc(t("Add stations"))}</button></span></li>`;
    } else if (tab === "albums") {
      ALBUMS = force || !ALBUMS ? await A("api/albums") : ALBUMS;
      ul.innerHTML = ALBUMS.length ? ALBUMS.map(albumLi).join("") : '<li class="empty">No albums found.<br>Add music in Settings → Music folders,<br>or plug in a USB stick.</li>';
    } else if (tab === "artists") {
      ALBUMS = ALBUMS || await A("api/albums");
      const m = new Map();
      ALBUMS.forEach((a) => { const k = a.artist || "Unknown artist"; if (!m.has(k)) m.set(k, { n: 0, file: a.file }); m.get(k).n++; });
      ul.innerHTML = [...m.keys()].sort((x, y) => x.localeCompare(y)).map((k) => `<li data-artist="${esc(k)}">${thumb(coverURL(m.get(k).file, 0, gridPx()), "note")}
        <div class="tx"><div class="a">${esc(k)}</div><div class="b">${m.get(k).n} album${m.get(k).n > 1 ? "s" : ""}</div></div></li>`).join("") || '<li class="empty">No artists.</li>';
    } else if (tab === "lists") {
      const pl = await A("api/playlists");
      ul.innerHTML = pl.length ? pl.map((x) => `<li data-pl="${esc(x.name)}">${thumb(coverURL(x.cover, 0, gridPx()), "list")}
        <div class="tx"><div class="a">${esc(x.name)}</div><div class="b">${x.count} song${x.count > 1 ? "s" : ""}${x.missing ? ` · ${x.missing} on a drive that is not plugged in` : ""}</div></div></li>`).join("")
        : '<li class="empty">No playlists yet.<br>Open an album and tap + next to a song.</li>';
    } else if (tab === "queue") {
      const q = await A("api/queue");
      ul.innerHTML = q.length ? q.map((x) => `<li data-pos="${x.pos}" class="${S.pos === x.pos ? "cur" : ""}">
        ${x.station ? thumb("api/logo/" + x.station, "radio") : thumb(coverURL(x.file, 0, PX(120)), "note")}
        <div class="tx"><div class="a"><span class="tt">${esc(x.title)}</span></div><div class="b ab"><span class="tt">${esc(x.artist)}</span>${badge(x.q, "", x.file)}</div></div></li>`).join("") : '<li class="empty">The queue is empty.</li>';
    }
  } catch (e) {
    if (e === STALE || seq !== renderSeq) return;
    ul.classList.remove("album"); applyLibMode(); ul.style.opacity = ""; albFrom = null;
    // the music player may be restarting for a moment (e.g. just after switching the player look): try again quietly
    if (tries < 4) { ul.innerHTML = '<li class="empty">' + esc(t("Loading…")) + '</li>'; const v0 = view; setTimeout(() => { if (view === v0 && libOpen) renderList(force, tries + 1); }, 2000); return; }
    ul.innerHTML = '<li class="empty">Could not load the list.</li>';
  }
}
const albumLi = (a, i) => `<li data-album="${i}" class="${S.album === a.album && S.source === "music" ? "cur" : ""}">${thumb(coverURL(a.file, a.cv, gridPx()), "note")}
  <div class="tx"><div class="a"><span class="tt">${esc(a.album)}</span></div><div class="b ab"><span class="tt">${esc(a.artist)}${a.year ? " · " + esc(a.year) : ""}</span>${badge(a.q, "", a.file)}</div></div></li>`;
function markCurrent() {
  $$("#list li").forEach((li) => {
    if (li.dataset.st !== undefined && STATIONS) li.classList.toggle("cur", STATIONS[+li.dataset.st].id === S.station);
    if (li.dataset.track !== undefined && view && view.tracks) li.classList.toggle("cur", view.tracks[+li.dataset.track].file === S.file);
    if (li.dataset.pos !== undefined) li.classList.toggle("cur", +li.dataset.pos === S.pos);
    if (li.dataset.pltrack !== undefined && view && view.tracks) li.classList.toggle("cur", (view.tracks[+li.dataset.pltrack] || {}).file === S.file);
  });
}
/* the buttons of an album / playlist page show what is going on, like the player's: pause while it plays,
   shuffle in gold while it is on. Only on the page whose music is playing; elsewhere they start that music. */
function ahCur() {
  if (!view || !S.source || S.state === "stop") return false;
  if (PLUG.some((p) => p.page(view))) return !!S.pctx && S.pctx.type === view.type && String(S.pctx.id) === String(view.id);
  if (S.source !== "music" || !view.tracks || !S.file || S.length !== view.tracks.length) return false;   // other length: the song plays from another list
  return (view.type === "album" || view.type === "playlist") && view.tracks.some((x) => x.file === S.file);
}
/* the page's cover, blurred, behind the songs instead of plain black (setting: "Cover in the background").
   Three looks – a: only the colours, b: a little blurred, c: the colours run into black. A sideways swipe changes it. */
const AB_LOOKS = ["a", "b", "c"], abLook = () => { const k = (CFG.display || {}).album_bg; return AB_LOOKS.includes(k) ? k : "a"; };
let abUrl = "", abDotsT = 0;
function ahBack(url) {
  let b = $("#ah-bg");
  if (!b) { b = document.createElement("div"); b.id = "ah-bg"; $("#lib").prepend(b); }
  abUrl = url && ambMode() !== "off" ? url : "";
  b.classList.toggle("on", !!abUrl);
  const key = abLook() + ((CFG.display || {}).theme || "") + abUrl, old = [...b.children];
  if (!abUrl) { b.innerHTML = ""; return; }
  if (old.length && old[old.length - 1].dataset.k === key) return;
  const n = document.createElement("div"); n.className = "ab ab-" + abLook(); n.dataset.k = key;
  n.innerHTML = "<i></i>"; b.appendChild(n);
  const end = () => old.forEach((x) => x.remove()), first = !old.length;
  if (still0()) { softBg(n.firstChild, abUrl); return end(); }
  n.style.opacity = "0";
  Promise.race([softBg(n.firstChild, abUrl), pause(500)]).then(() => { n.style.opacity = ""; if (!n.isConnected) return; const f = fadeIn(n, first ? 520 : 380); f.onfinish = end; f.oncancel = end; });
}
function abStep(step) {
  const k = AB_LOOKS[(AB_LOOKS.indexOf(abLook()) + step + AB_LOOKS.length) % AB_LOOKS.length];
  CFG.display = CFG.display || {}; CFG.display.album_bg = k;
  ahBack(abUrl);
  let d = $("#ab-dots"); if (!d) { d = document.createElement("div"); d.id = "ab-dots"; d.className = "pl-dots"; $("#lib").appendChild(d); }
  d.innerHTML = AB_LOOKS.map((x) => `<i class="${x === k ? "on" : ""}"></i>`).join("");
  d.classList.add("show"); clearTimeout(abDotsT); abDotsT = setTimeout(() => d.classList.remove("show"), 1800);
  post("api/config", { display: { album_bg: k } }).catch(() => {});
}
(() => {
  const L = $("#lib"); let x0 = null, y0 = 0, t0 = 0;
  const ok = (e) => abUrl && $("#list").classList.contains("album") && !e.target.closest("button, input, a, header, .l-now");
  const down = (e, p) => { x0 = ok(e) ? p.clientX : null; y0 = p.clientY; t0 = Date.now(); };
  const up = (p) => {
    if (x0 == null) return; const dx = p.clientX - x0, dy = p.clientY - y0; x0 = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.6 && Date.now() - t0 < 1200) { swallowClick = Date.now() + 300; abStep(dx < 0 ? 1 : -1); }
  };
  L.addEventListener("touchstart", (e) => { if (e.touches.length === 1) down(e, e.touches[0]); else x0 = null; }, { passive: true });
  L.addEventListener("touchend", (e) => up(e.changedTouches[0]), { passive: true });
  L.addEventListener("touchcancel", () => (x0 = null), { passive: true });
  L.addEventListener("pointerdown", (e) => { if (e.pointerType !== "touch") down(e, e); });
  L.addEventListener("pointerup", (e) => { if (e.pointerType !== "touch") up(e); });
})();
function ahSync() {
  const ul = $("#list"); if (!ul || !ul.querySelector(".alb-hero")) return;
  const cur = ahCur(), play = cur && S.state === "play", shuf = cur && !!S.random;
  $$('[data-ah="play"], [data-ah="pl-play"], [data-xplay]', ul).forEach((b) => {
    const k = play ? "pause" : "play"; if (b.dataset.st === k) return;
    b.dataset.st = k; const l = t(play ? "Pause" : "Play"), sp = b.querySelector("span");
    b.querySelector("svg, .ic").outerHTML = ic(k); if (sp) sp.textContent = l; b.setAttribute("aria-label", l);
  });
  $$('[data-ah="shuffle"], [data-ah="pl-shuffle"], [data-xshuf]', ul).forEach((b) => { b.classList.toggle("shuf-on", shuf); b.setAttribute("aria-pressed", shuf); });
}
/* a tap on play / shuffle of the page that is playing: pause, go on, shuffle on / off. true = done */
function ahTap(b) {
  if (!b || !ahCur()) return false;
  const k = b.dataset.ah || "";
  if (k === "play" || k === "pl-play" || b.dataset.xplay !== undefined) { S.state = S.state === "play" ? "pause" : "play"; cmd("toggle"); }
  else if (k === "shuffle" || k === "pl-shuffle" || b.dataset.xshuf !== undefined) { S.random = !S.random; cmd("random"); }
  else return false;
  ahSync(); return true;
}
async function playAlbum(a, pos) { try { await post("api/playalbum", { album: a.album, artist: a.artist, dir: a.dir || "", pos }); } catch (e) { toast(e.message); } }
/* after picking music: the full-screen library stays open (tap empty space or the small now-playing card for the
   big player); the side panel and small screens go to the player as before */
function afterPlay() {
  if (libOpen) playerFrom = { tab, home: libFromHome, t: Date.now() };
  homeForced = false;
  if (libOpen) { route(); return; }
  route();
  openLib(false);
}
$("#list").addEventListener("click", async (e) => {
  if (libOpen && !e.target.closest("li, button, a, input") && S.source) {   // empty space → the player
    homeForced = false; openLib(false); route(); renderPlayer(); return;
  }
  const add = e.target.closest("[data-add]");
  if (add && view && view.tracks) { e.stopPropagation(); return plPicker([view.tracks[+add.dataset.add].file]); }
  const rm = e.target.closest("[data-plrm]");
  if (rm && view && view.type === "playlist") {
    e.stopPropagation();
    try { await post("api/playlist/remove", { name: view.name, pos: +rm.dataset.plrm }); await renderList(true); } catch (err) { toast(err.message); }
    return;
  }
  if (ahTap(e.target.closest("[data-ah], [data-xplay], [data-xshuf]"))) { e.stopPropagation(); return; }
  for (const p of PLUG) if (await p.click(e)) return;
  const ah0 = e.target.closest("[data-ah]");
  if (ah0 && ah0.dataset.ah === "addall" && view && view.tracks) return plPicker(view.tracks.map((t) => t.file));
  if (ah0 && view && view.type === "playlist") {
    const k = ah0.dataset.ah;
    try {
      if (k === "pl-del") {
        if (!await confirmBox(`Delete the playlist “${view.name}”? The songs stay on the drive.`, "Delete", true)) return;
        await post("api/playlist/delete", { name: view.name }); view = null; return renderList(true);
      }
      await post("api/playlist/play", { name: view.name, shuffle: k === "pl-shuffle" });
      afterPlay();
    } catch (err) { toast(err.message); }
    return;
  }
  const ah = e.target.closest("[data-ah]");
  if (ah && view && view.type === "album") {
    try {
      await playAlbum(view.a, 0);
      if (ah.dataset.ah === "shuffle" && !S.random) await post("api/cmd", { cmd: "random" });
      if (ah.dataset.ah === "play" && S.random) await post("api/cmd", { cmd: "random" });
      afterPlay();
    } catch (err) { toast(err.message); }
    return;
  }
  const li = e.target.closest("li"); if (!li || li.classList.contains("empty") || li.classList.contains("alb-hero")) return;
  const sc = $("#list").scrollTop; rootSave(true);
  try {
    if (li.dataset.album !== undefined) {
      if (view) view.scroll = sc; else rootScroll = sc;
      { const th = li.querySelector(".th"), im = th && th.querySelector("img"); albFrom = th ? { r: th.getBoundingClientRect(), rad: getComputedStyle(th).borderRadius, src: im && im.complete && im.naturalWidth ? im.currentSrc : "" } : {}; }   // the cover grows out of the tile
      view = { type: "album", a: ALBUMS[+li.dataset.album], parent: view }; return renderList(true);
    }
    if (li.dataset.pl !== undefined) { rootScroll = sc; view = { type: "playlist", name: li.dataset.pl, parent: null }; return renderList(true); }
    if (li.dataset.pltrack !== undefined) { await post("api/playlist/play", { name: view.name, pos: view.tracks[+li.dataset.pltrack].pos }); return afterPlay(); }
    if (li.dataset.artist !== undefined) { rootScroll = sc; view = { type: "artist", artist: li.dataset.artist, parent: null }; return renderList(true); }
    if (li.dataset.track !== undefined) await playAlbum(view.a, +li.dataset.track);
    else if (li.dataset.pos !== undefined) await post("api/playpos", { pos: +li.dataset.pos });
    else if (li.dataset.st !== undefined) {
      // like an album – the station logo flies from its tile into the player
      const th = li.querySelector(".th"), im = th && th.querySelector("img");
      const from = th && th.getBoundingClientRect(), src = im && im.complete && im.naturalWidth ? im.currentSrc : "";
      th && th.animate([{ transform: "scale(1)" }, { transform: "scale(.94)" }, { transform: "scale(1)" }], { duration: 260, easing: "ease-out" });
      await post("api/stations/play", { id: STATIONS[+li.dataset.st].id });
      await flyToPlayer(src, from, true);
      return;
    }
    afterPlay();
  } catch (err) { toast(err.message); }
});

/* ============================================================ settings */
let sPage = "main";
$$("[data-open=settings]").forEach((b) => b.onclick = () => openSettings("main"));
/* on wide screens the settings get a side bar with seven sections; a section's pages are tabs */
const S_GROUPS = [
  ["overview", "home", "Overview", ["main"]],
  ["audio", "vol", "Audio", ["audio"]],
  ["display", "screen", "Display", ["display", "icons", "vu", "clock", "lang"]],
  ["network", "wifi", "Network", ["wifi"]],
  ["sources", "music", "Sources", ["services", "folders", "radio", "weather"]],
  ["lights", "bulb", "Lights & controls", ["light", "oled", "encoder"]],
  ["system", "gear", "System", ["system", "help", "legal"]],
];
const S_SHORT = { main: "Overview", audio: "Output", vu: "VU meters", display: "Screen", icons: "Icons", clock: "Always on", lang: "Language", wifi: "Wi-Fi", name: "Device name",
  services: "Streaming", folders: "Music folders", files: "Music folders", radio: "Radio", weather: "Weather", light: "LED strip", oled: "OLED", encoder: "Encoder", system: "Updates", legal: "About", help: "Help" };
// the small 5" screens (800 × 480): settings stay one simple column, no brightness controls
// 5" and 7" screens (up to 1100×640) – no standby for now, only on the big screen
const smallScr = () => innerWidth <= 1100 && innerHeight <= 640 && innerWidth > innerHeight;
const isSM5 = () => innerWidth <= 900 && innerHeight <= 560 && innerWidth > innerHeight;
const sSide = () => false;   // no side bar any more – the settings start with the home-screen icons, pages show their tabs on top
function sGroupOf(page) { const pg = page === "files" ? "folders" : page; return S_GROUPS.find((g) => g[3].includes(pg)) || S_GROUPS[0]; }
function renderSideNav() {
  document.documentElement.classList.toggle("SM5", isSM5());
  const on = sSide() && !(sPage === "main" && sGrid());
  const gridPg = (sPage === "main" || isGPage(sPage)) && sGrid();
  document.documentElement.classList.toggle("S-grid", gridPg);
  document.documentElement.classList.toggle("S-side", on);
  const tabs = false;   // no tab row – the big icons lead to every page
  document.documentElement.classList.toggle("S-tabs", tabs);
  document.documentElement.classList.toggle("S-nosub", sGrid());
  if (!on) {
    $("#s-side").innerHTML = "";
    const g = sGroupOf(sPage), cur = sPage === "files" ? "folders" : sPage;
    $("#s-tabs").innerHTML = tabs && g[3].length > 1 ? g[3].filter((pg) => pg !== "dgrid").map((pg) => `<button class="${pg === cur ? "on" : ""}" data-page="${pg}">${esc(t(S_SHORT[pg] || pg))}</button>`).join("") : "";
    return;
  }
  const g = sGroupOf(sPage), cur = sPage === "files" ? "folders" : sPage;
  $("#s-side").innerHTML = `<div class="ss-brand ss-logo"><img src="logo-one.png" alt="one"><img src="logo-player.png" alt="audio player"></div>` +
    S_GROUPS.filter((x) => x[0] !== "overview").map((x) => `<button class="ss-it${x === g ? " on" : ""}" data-g="${x[0]}">${sTile(x[1])}<span>${esc(t(x[2]))}</span></button>`).join("");
  $("#s-tabs").innerHTML = g[3].length > 1 ? g[3].map((pg) => `<button class="${pg === cur ? "on" : ""}" data-page="${pg}">${esc(t(S_SHORT[pg] || pg))}</button>`).join("") : "";
}
$("#s-side").addEventListener("click", (e) => { const b = e.target.closest(".ss-it"); if (!b) return; const g = S_GROUPS.find((x) => x[0] === b.dataset.g); if (g) openSettings(g[3][0]); });
$("#s-tabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-page]"); if (b) openSettings(b.dataset.page); });
// on landscape screens the settings start with big icons like the home screen (swipe left/right for more);
// an icon opens its page, "back" returns to the icons
const sGrid = () => false;   // the main settings page is the list again (testers preferred it to the big icons)
$("#s-back").onclick = () => (sPage === "files" ? openSettings("folders") : sPage === "main" ? closeSettings() : sPage === "lang" ? openSettings("system") : sPage === "oled" || sPage === "encoder" ? openSettings("extras") : isGPage(sPage) ? openSettings("main") : sGrid() ? openSettings(sBackOf(sPage)) : sGrid() || !sSide() ? openSettings("main") : closeSettings());
function openSettings(page) { if (!settingsOpen && !still0()) fadeIn($("#settings"), 300); settingsOpen = true; libOpen && openLib(false); sPage = page || "main"; if (sPage === "main" && sSide() && !sGrid()) sPage = "audio"; route(); renderSettings(); }
// one icon per group (no doubles); inside, the group's pages are the tabs on top
// every group opens its own row of big icons (a group with one page opens that page straight away)
const S_TILES = [["audio", "vol", "Audio"], ["g-display", "screen", "Display"], ["wifi", "wifi", "Network"],
  ["g-sources", "music", "Sources"], ["g-lights", "bulb", "Lights & controls"], ["g-system", "gear", "System"]];
const G_TILES = {
  display: [["display", "screen", "Screen"], ["icons", "grid", "Icons"], ["vu", "knob", "VU meters"], ["clock", "clock", "Always on"], ["lang", "globe", "Language"]],
  sources: [["services", "airplay", "Streaming"], ["folders", "folder", "Music folders"], ["radio", "radio", "Radio"], ["weather", "sun", "Weather"]],
  lights: [["light", "bulb", "LED strip"], ["oled", "screen", "OLED"], ["encoder", "knob", "Encoder"]],
  system: [["system", "update", "Updates"], ["help", "help", "Help"], ["legal", "info", "About"]],
};
const isGPage = (pg) => /^g-/.test(pg || "");
function sBackOf(pg) { const g = sGroupOf(pg); return sGrid() && G_TILES[g[0]] ? "g-" + g[0] : "main"; }
const IS_OPTS = [["colour", "Colourful"], ["graphite", "Graphite"], ["gold", "Black & gold"]];   // only these three, one shape (name below)
const S_TCOL = { "g-display": "#0a84ff", "g-network": "#34c759", "g-sources": "#ff2d55", "g-lights": "#ffcc00", "g-system": "#8e8e93", name: "#8e8e93", folders: "#ff9500", radio: "#ff3b30", weather: "#ffb800", oled: "#0a84ff", encoder: "#ff6b3d", help: "#34c759", legal: "#8e8e93", audio: "#ff9500", display: "#0a84ff", icons: "#ff2d55", vu: "#ff6b3d", clock: "#30b0c7", lang: "#34c759", wifi: "#34c759", services: "#ff2d55", light: "#ffcc00", system: "#8e8e93" };
function sgDots() {
  const r = $("#sg-row"), d = $("#sg-dots"); if (!r || !d) return;
  const aps = r.querySelectorAll(".ih-ap"), n = Math.ceil(aps.length / 4), step = aps[4] ? aps[4].offsetLeft - aps[0].offsetLeft : r.clientWidth;
  const cur = Math.min(n - 1, Math.round(r.scrollLeft / Math.max(1, step)));
  d.innerHTML = n > 1 ? Array.from({ length: n }, (_, i) => `<i class="${i === cur ? "on" : ""}"></i>`).join("") : "";
}
function closeSettings() { settingsOpen = false; sLastPage = ""; oskHide(); route(); }

/* ---------- picture sliders: on the screen itself (DDC/CI) or, if it can't, in software */
const slider = (key, label, val, min, max, unit) => `<div class="sl"><div class="sl-h"><span>${esc(label)}</span><b id="slv-${key}">${val}${unit || ""}</b></div>
  <input type="range" min="${min}" max="${max}" value="${val}" data-sl="${key}" data-unit="${unit || ""}"></div>`;
function bindSliders(box, onChange) {
  const tm = {};
  box.querySelectorAll("input[data-sl]").forEach((r) => r.addEventListener("input", () => {
    const k = r.dataset.sl, v = +r.value;
    $("#slv-" + k).textContent = v + r.dataset.unit;
    clearTimeout(tm[k]); tm[k] = setTimeout(() => onChange(k, v), 220);
  }));
}
function applyPicture() {
  /* only a plain dimmer layer – a CSS filter on the whole page made Chromium redraw every frame (laggy touch) */
  const p = (CFG.display || {}).picture || {}, h = document.documentElement;
  h.style.filter = "";
  const b = Math.min(100, Math.max(1, p.brightness ?? 100));
  let d = $("#dimmer");
  if (!KIOSK || b >= 100) { if (d) d.remove(); return; }
  if (!d) { d = document.createElement("div"); d.id = "dimmer"; h.appendChild(d); }
  d.style.opacity = ((100 - b) / 100).toFixed(2);
}
async function renderPicture() {
  const box = $("#pic"); if (!box) return;
  let d = { supported: false, controls: [] };
  try { d = await api("api/display/ddc"); } catch (_) {}
  if (!$("#pic")) return;
  const p = CFG.display.picture = Object.assign({ brightness: 100, contrast: 100, saturate: 100, warmth: 0 }, CFG.display.picture || {});
  if (d.supported) d.controls = d.controls.filter((x) => x.code === "10");   // brightness only
  if (!d.controls || !d.controls.length) d.supported = false;
  const hw = d.supported ? d.controls.map((x) => slider("ddc" + x.code, x.label, x.value, x.code === "10" ? Math.min(1, x.max) : 0, x.max)).join("") : "";
  p.brightness = Math.min(100, Math.max(1, p.brightness ?? 100));
  const sw = slider("brightness", "Brightness", p.brightness, 1, 100, "%");
  box.innerHTML = d.supported ? `<div class="sl-box">${hw}</div>` : `<div class="sl-box">${sw}</div>`;   // just the slider
  bindSliders(box, async (k, v) => {
    if (k.startsWith("ddc")) return post("api/display/ddc", { code: k.slice(3), value: v }).catch((e) => toast(e.message));
    p[k] = v; applyPicture();
    await post("api/config", { display: CFG.display }).catch((e) => toast(e.message));
  });
}
// a choice shown as real pictures (backgrounds, icons, clock styles, VU looks)
const pickH = (label, key, opts, cur, img) => `${label ? `<div class="s-label">${esc(t(label))}</div>` : ""}<div class="pick-grid${img("x").includes("-s.") ? " pick-s" : ""}" data-pick="${key}">${opts.map(([v, lab]) =>
  `<button class="pick${String(v) === String(cur) ? " on" : ""}" data-v="${esc(v)}"><img src="${img(v)}" alt="" loading="lazy" decoding="async"><span>${esc(t(lab))}</span></button>`).join("")}</div>`;
function bindPick(root, cb) {
  $$("[data-pick]", root).forEach((g) => g.addEventListener("click", (e) => {
    const b = e.target.closest(".pick"); if (!b) return;
    $$("[data-pick=\"" + g.dataset.pick + "\"] .pick", root).forEach((x) => x.classList.toggle("on", x === b)); cb(g.dataset.pick, b.dataset.v);
  }));
}
const thumbSM = () => (isSM5() ? "-s" : "");
// every choice is one row – label left, buttons right (long choices: label above, buttons below)
const segH = (label, key, opts, cur) => `<div class="s-r${opts.length > 5 || String(label).length > 34 ? " st" : ""}"><span class="s-rl">${label}</span><div class="seg" data-seg="${key}">${opts.map(([v, t, i]) =>
  `<button data-v="${esc(v)}" class="${String(v) === String(cur) ? "on" : ""}">${i ? ic(i) : ""}${esc(t)}</button>`).join("")}</div></div>`;
// song recognition for the turntable – what it is doing right now
function lrecNote(r) {
  const n = $("#lrec-note"); if (!n || !r) return;
  const st = (r.shazam || {}).state, on = r.on ?? (CFG.linein || {}).recognize;
  n.textContent = !on ? t("Shows the title and cover of the record that is playing. Uses the unofficial Shazam service (experimental) – it may stop working at any time.")
    : st === "installing" ? t("Installing song recognition… (a few minutes, needs the internet)")
    : st === "failed" ? t("Song recognition could not be installed on this player.")
    : st === "ready" ? t("Song recognition is on. A song is recognised about 10 seconds after it starts.") : t("Starting…");
  if (on && st === "installing") setTimeout(() => post("api/linein/recognize/status").then(lrecNote).catch(() => {}), 5000);
}
// grouped settings – a card with a title, one option per row (label left, choice right)
const grpH = (icon, title, rows, note) => `<section class="s-grp"><div class="s-gh">${sTile(icon)}<span>${esc(t(title))}</span></div><div class="s-gb">${rows}</div>${note ? `<p class="note">${esc(t(note))}</p>` : ""}</section>`;
const rowSeg = (label, key, opts, cur) => `<div class="s-r"><span class="s-rl">${esc(t(label))}</span><div class="seg" data-seg="${key}">${opts.map(([v, tx]) =>
  `<button data-v="${esc(v)}" class="${String(v) === String(cur) ? "on" : ""}">${esc(t(tx))}</button>`).join("")}</div></div>`;
// settings icons on the same tiles as the home screen (they follow the chosen icon style: gold, silver, copper …)
const S_ICOL = { help: "#34c759", plug: "#af52de", globe: "#0a84ff", grid: "#ff2d55", vol: "#ff9500", dac: "#ff9500", screen: "#0a84ff", clock: "#5e5ce6", knob: "#ff6b3d", info: "#8e8e93", wifi: "#34c759",
  music: "#ff2d55", folder: "#ff9500", radio: "#ff2d55", airplay: "#0a84ff", sun: "#ffb800", bulb: "#ffcc00", gear: "#8e8e93", update: "#30b0c7", home: "#8e8e93" };
const sTile = (icon) => `<span class="ih-ic s-ic" style="--c:${S_ICOL[icon] || "#8e8e93"}">${ic(icon)}</span>`;
const item = (page, icon, title, sub) => `<button class="s-item" data-page="${page}">${sTile(icon)}<span class="tx"><b>${esc(title)}</b><small>${esc(sub)}</small></span>${ic("chev", "chev")}</button>`;

/* one pattern for every settings page – a single column of groups; each row: name and a short explanation on the left,
   its control on the right. Nothing else is used on these pages.
     sGrp(title, rows)   sRow(name, sub, control)   sSeg = buttons   sPickRow = many choices (opens under the row)
     sTg = switch        sSl = slider               sWide = something over the full width (pictures, lists) */
const sGrp = (title, rows) => `<section class="sx-g">${title ? `<h2 class="sx-t">${esc(t(title))}</h2>` : ""}<div class="sx-c">${rows}</div></section>`;
const sRow = (name, sub, ctl, cls) => `<div class="sx-r ${cls || ""}"><span class="sx-l"><b>${esc(t(name))}</b>${sub ? `<small>${esc(t(sub))}</small>` : ""}</span><div class="sx-x">${ctl || ""}</div></div>`;
const sVal = (name, sub, val) => sRow(name, sub, `<span class="sx-v">${esc(val)}</span>`, "in");
const sSegB = (key, opts, cur, attr) => `<div class="seg" data-${attr || "seg"}="${key}">${opts.map(([v, tx, i]) => `<button data-v="${esc(v)}" class="${String(v) === String(cur) ? "on" : ""}">${i ? ic(i) : ""}${esc(t(tx))}</button>`).join("")}</div>`;
const sSeg = (name, sub, key, opts, cur) => sRow(name, sub, sSegB(key, opts, cur));
const sPickRow = (name, sub, key, opts, cur, attr) => `<button class="sx-r sx-pk in" aria-expanded="false"><span class="sx-l"><b>${esc(t(name))}</b>${sub ? `<small>${esc(t(sub))}</small>` : ""}</span><span class="sx-x"><span class="sx-v">${esc(t((opts.find((o) => String(o[0]) === String(cur)) || ["", "–"])[1]))}</span>${ic("chev", "chev")}</span></button><div class="sx-more" hidden>${sSegB(key, opts, cur, attr)}</div>`;
const sTg = (name, sub, key, on) => sRow(name, sub, `<button class="toggle ${on ? "on" : ""}" data-svc="${key}" aria-label="${esc(t(name))}" aria-pressed="${!!on}"></button>`, "in");
/* a switch that reports like a pair of buttons: bindSeg's callback gets (key, vOn | vOff) */
const sTgSeg = (name, sub, key, on, vOn, vOff) => sRow(name, sub, `<button class="toggle ${on ? "on" : ""}" data-tg="${key}" data-on="${vOn}" data-off="${vOff}" aria-label="${esc(t(name))}" aria-pressed="${!!on}"></button>`, "in");
const sSl = (name, sub, key, val, min, max, unit, id) => sRow(name, sub, `<div class="sx-sl sl"${id ? ` id="${id}"` : ""}><input type="range" min="${min}" max="${max}" value="${val}" data-sl="${key}" data-unit="${unit || ""}" aria-label="${esc(t(name))}"><b id="slv-${key}">${val}${unit || ""}</b></div>`);
const sBtn = (name, sub, id, label, icon, solid) => sRow(name, sub, `<button class="pill${solid ? " solid" : ""}" id="${id}">${icon ? ic(icon) : ""}${esc(t(label))}</button>`, "in");
const sIn = (name, sub, id, attrs) => sRow(name, sub, `<input class="s-input" id="${id}" autocomplete="off" spellcheck="false" ${attrs || ""}>`);
const sWide = (html, cls) => `<div class="sx-w ${cls || ""}">${html}</div>`;
const sPage1 = (html) => `<div class="sx">${html}</div>`;
$("#s-body").addEventListener("click", (e) => {
  const pk = e.target.closest(".sx-pk");
  if (pk) { const m = pk.nextElementSibling, open = m.hidden; m.hidden = !open; pk.setAttribute("aria-expanded", open); if (open) requestAnimationFrame(() => m.scrollIntoView({ block: "nearest", behavior: "smooth" })); return; }
  const o = e.target.closest(".sx-more button"); if (!o) return;
  const m = o.closest(".sx-more"), p = m.previousElementSibling; p.querySelector(".sx-v").textContent = (o.querySelector(".t") || o).textContent;
  setTimeout(() => { m.hidden = true; p.setAttribute("aria-expanded", "false"); }, 180);
});

/* ---- file manager: copy music from a USB stick / network share to the player's own music folder ---- */
let fmPath = "", fmMode = "", fmFrom = "";
const fmSel = new Set(), fmPicked = [];
let fmTimer = 0;
const fmSize = (b) => b == null ? "" : b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " kB";
async function fmRender(body, my) {
  clearTimeout(fmTimer);
  let d; try { d = await api("api/fm/list?path=" + encodeURIComponent(fmPath)); } catch (e) { fmPath = ""; d = await api("api/fm/list?path="); }
  if (my !== sSeq) return;
  const parts = fmPath ? fmPath.split("/") : [], home = d.home, root = !fmPath;
  const label = (n) => n.replace(/^(nas|usb)-/, "").replace(/^local-music$/, t("Player storage (own music)"));
  const rows = d.items.map((x) => {
    const rel = (fmPath ? fmPath + "/" : "") + x.name, sel = fmSel.has(rel);
    return `<div class="row fm-row" data-p="${esc(rel)}" data-d="${x.dir ? 1 : 0}">${root ? "" : `<button class="fm-ck ${sel ? "on" : ""}" data-ck="${esc(rel)}" aria-label="Select">${sel ? ic("check") : ""}</button>`}
      <span class="fm-open">${ic(x.dir ? "folder" : "music")}<span class="tx"><b>${esc(root ? label(x.name) : x.name)}</b><small>${root ? (x.free != null ? esc(fmSize(x.free)) + " " + esc(t("free")) : "") : esc(fmSize(x.size))}</small></span></span></div>`;
  }).join("") || `<p class="note">${esc(t("This folder is empty."))}</p>`;
  const n = fmSel.size, pick = fmMode === "pick";
  if (pick) {
    const dirs = d.items.filter((x) => x.dir && (!root || x.w));
    body.innerHTML = `<div class="fm">
      <div class="fm-bar"><span class="fm-path"><b>${esc(t("Copy to…"))}</b> ${esc(t("Choose the destination folder"))}</span></div>
      <div class="fm-bar"><button class="pill" id="fm-up">${ic("back")}${esc(t("Back"))}</button><span class="fm-path">${esc(fmPath ? parts.map((x, i) => i ? x : label(x)).join(" › ") : "")}</span></div>
      <div class="fm-list">${dirs.map((x) => `<div class="row fm-row" data-p="${esc((fmPath ? fmPath + "/" : "") + x.name)}" data-d="1"><span class="fm-open">${ic("folder")}<span class="tx"><b>${esc(root ? label(x.name) : x.name)}</b>${root && x.free != null ? `<small>${esc(fmSize(x.free))} ${esc(t("free"))}</small>` : ""}</span></span></div>`).join("") || `<p class="note">${esc(t("No subfolders here."))}</p>`}</div>
      <div class="fm-act" id="fm-act">${fmPath ? `<button class="pill solid" id="fm-here">${ic("download")}${esc(t("Copy here"))} (${fmPicked.length})</button><button class="pill" id="fm-new">${ic("plus")}${esc(t("New folder"))}</button>` : ""}<button class="pill" id="fm-cancel">${esc(t("Cancel"))}</button></div><div class="fm-prog" id="fm-prog" hidden></div></div>`;
    const back = () => { fmMode = ""; fmPath = fmFrom; fmPicked.forEach((k) => fmSel.add(k)); renderSettings(); };
    $("#fm-cancel").onclick = back;
    $("#fm-up").onclick = () => { fmPath = parts.slice(0, -1).join("/"); renderSettings(); };
    $$(".fm-row", body).forEach((r) => r.querySelector(".fm-open").onclick = () => { fmPath = r.dataset.p; renderSettings(); });
    const here = $("#fm-here"); if (here) here.onclick = async () => { try { await post("api/fm/copy", { items: fmPicked.slice(), dest: fmPath }); fmRunning = true; fmWatch(); fmMode = ""; fmPath = fmFrom; fmPicked.length = 0; fmSel.clear(); renderSettings(); setTimeout(() => fmPoll($("#s-body")), 400); } catch (e) { toast(e.message); } };
    const nf2 = $("#fm-new"); if (nf2) nf2.onclick = () => {
      $("#fm-act").innerHTML = `<input class="s-input" id="fm-name" placeholder="${esc(t("Folder name"))}" autocomplete="off" spellcheck="false"><button class="pill solid" id="fm-mk">${esc(t("Save"))}</button>`;
      $("#fm-mk").onclick = async () => { try { await post("api/fm/mkdir", { path: fmPath, name: $("#fm-name").value }); renderSettings(); } catch (e) { toast(e.message); } };
      $("#fm-name").focus();
    };
    return;
  }
  body.innerHTML = `<div class="fm">
    <div class="fm-bar"><button class="pill" id="fm-up">${ic("back")}${esc(t(root ? "Back to the list" : "Back"))}</button><span class="fm-path">${esc(fmPath ? parts.map((x, i) => i ? x : label(x)).join(" › ") : t("Choose a folder"))}</span></div>
    <div class="fm-list">${rows}</div>
    <div class="fm-act" id="fm-act">
      ${!root ? `<button class="pill solid" id="fm-copy" ${n ? "" : "disabled"}>${ic("download")}${esc(t("Copy to…"))}${n ? " (" + n + ")" : ""}</button>` : ""}
      ${home ? `<button class="pill" id="fm-new">${ic("plus")}${esc(t("New folder"))}</button><button class="pill danger" id="fm-del" ${n ? "" : "disabled"}>${ic("trash")}${esc(t("Delete"))}${n ? " (" + n + ")" : ""}</button>` : ""}
      ${!root ? `<button class="pill" id="fm-all">${esc(t("Select all"))}</button>` : ""}
    </div><div class="fm-prog" id="fm-prog" hidden></div></div>`;
  const go = (p) => { fmPath = p; fmSel.clear(); renderSettings(); };  // (moving between folders starts a new selection)
  $("#fm-up").onclick = () => { if (!fmPath) return openSettings("folders"); go(parts.slice(0, -1).join("/")); };
  $$(".fm-row", body).forEach((r) => { r.querySelector(".fm-open").onclick = () => { if (r.dataset.d === "1") go(r.dataset.p); else { const c = r.querySelector(".fm-ck"); c && c.click(); } }; });
  $$(".fm-ck", body).forEach((b) => b.onclick = () => { const k = b.dataset.ck; fmSel.has(k) ? fmSel.delete(k) : fmSel.add(k); renderSettings(); });
  const all = $("#fm-all"); if (all) all.onclick = () => { d.items.forEach((x) => fmSel.add((fmPath ? fmPath + "/" : "") + x.name)); renderSettings(); };
  const cp = $("#fm-copy"); if (cp) cp.onclick = () => { fmPicked.length = 0; fmPicked.push(...fmSel); fmFrom = fmPath; fmMode = "pick"; fmPath = ""; renderSettings(); };
  const dl = $("#fm-del"); if (dl) dl.onclick = async () => { if (await confirmBox(t("Delete the selected items? This cannot be undone."), "Delete", true)) { try { await post("api/fm/delete", { items: [...fmSel] }); fmSel.clear(); ALBUMS = null; renderSettings(); } catch (e) { toast(e.message); } } };
  const nf = $("#fm-new"); if (nf) nf.onclick = () => {
    $("#fm-act").innerHTML = `<input class="s-input" id="fm-name" placeholder="${esc(t("Folder name"))}" autocomplete="off" spellcheck="false"><button class="pill solid" id="fm-mk">${esc(t("Save"))}</button>`;
    $("#fm-mk").onclick = async () => { try { await post("api/fm/mkdir", { path: fmPath, name: $("#fm-name").value }); renderSettings(); } catch (e) { toast(e.message); } };
    $("#fm-name").focus();
  };
  fmPoll(body, true);
}
let fmRunning = false, fmWatchT = null, fanT = null;
async function fmWatch() {            // keeps the clock/VU screensaver away while a copy runs, on any page
  clearTimeout(fmWatchT);
  const j = await api("api/fm/job").catch(() => null);
  fmRunning = !!(j && j.state === "running");
  if (fmRunning) { lastTouch = Date.now(); fmWatchT = setTimeout(fmWatch, 2000); }
}
async function fmPoll(body, quiet) {
  clearTimeout(fmTimer);
  fmWatch();
  const j = await api("api/fm/job").catch(() => null), box = $("#fm-prog");
  if (!j || !box || sPage !== "files") return;
  if (j.state === "running") {
    const pc = j.total ? Math.round(j.done / j.total * 100) : 0;
    box.hidden = false; box.innerHTML = `<b>${esc(t("Copying…"))} ${pc}%</b><small>${esc(j.file || "")}</small><i style="width:${pc}%"></i>`;
    fmTimer = setTimeout(() => fmPoll(body), 700);
  } else if (j.state === "done" && !quiet) {
    box.hidden = true; ALBUMS = null; toast(t("Copied. The player is scanning the new music.")); renderSettings();
  } else if (j.state === "error" && !quiet) { box.hidden = true; toast(j.error); }
}

let sSeq = 0;
const sCache = {};
/* answer within ms, else the last known answer (or {}): a slow Wi-Fi or sound card query never leaves the page empty */
function quick(path, ms = 1200) {
  const p = api(path).then((r) => (sCache[path] = r)).catch(() => sCache[path] || {});
  return Promise.race([p, new Promise((ok) => setTimeout(() => ok(sCache[path] || {}), ms))]);
}
let sLastPage = "", sSame = false;
async function renderSettings() {
  // re-drawing the same page (after a change) keeps the scroll position – no jump back to the top
  const body0 = $("#s-body"), y = body0.scrollTop;
  sSame = settingsOpen && sPage === sLastPage; sLastPage = sPage;
  await renderSettingsPage();
  cardify(); fitRows();
  if (sSame) { body0.scrollTop = y; requestAnimationFrame(() => (body0.scrollTop = y)); }
}
// every settings page sits on tidy cards (pages that build their own groups are left alone)
const CARD_SKIP = new Set(["main", "display", "icons", "lang", "files", "legal", "help"]);
// a row whose buttons don't fit next to the label puts them under it instead
function fitRows() { $$("#s-body .s-r:not(.st)").forEach((r) => { const g = r.querySelector(":scope > .seg"); if (g && g.scrollWidth > g.clientWidth + 2) r.classList.add("st"); });
  $$("#s-body .sx-r:not(.st):not(.in)").forEach((r) => { const g = r.querySelector(".sx-x > .seg"); if (g && g.scrollWidth > g.clientWidth + 2) r.classList.add("st"); }); }
function cardify() {
  if (CARD_SKIP.has(sPage) || isGPage(sPage)) return;
  const body = $("#s-body"); if (!body || body.querySelector(".s-grp, .sx")) return;
  const boxes = [...body.querySelectorAll(":scope > .s-wide, :scope > .s-cols > div, :scope > div[style]")];
  (boxes.length ? boxes : [body]).forEach((bx) => {
    if (!bx.children.length) return;
    const sec = document.createElement("section"); sec.className = "s-grp s-auto";
    while (bx.firstChild) sec.appendChild(bx.firstChild);
    bx.appendChild(sec);
  });
}
async function renderSettingsPage() {
  const my = ++sSeq;
  const body = $("#s-body"), foot = $("#s-foot");
  const T = { main: "Settings", "g-display": "Display", "g-network": "Network", "g-sources": "Sources", "g-lights": "Lights & controls", "g-system": "System", icons: "Icon style", legal: "About & legal", help: "Help & support", extras: "Accessories", encoder: "Rotary encoder", light: "Ambient light", oled: "OLED display", audio: "Audio output", display: "Display", wifi: "Wi-Fi", name: "Device name", clock: "Always on",
    lang: "Language", weather: "Weather location", vu: "VU meters", folders: "Music folders", files: "File manager", services: "Streaming & Bluetooth", radio: "Radio stations", ...Object.fromEntries(PLUG.map((p) => [p.key, p.title])), system: "System & updates" };
  if (!T[sPage]) sPage = "main";     // unknown page: the main list, never an empty page
  $("#s-title").textContent = T[sPage];
  renderSideNav();
  foot.textContent = "";
  if (sPage !== "main" && !sSame) body.innerHTML = '<p class="note">Loading…</p>';
  if (isGPage(sPage) && !sGrid()) sPage = (G_TILES[sPage.slice(2)] || [["main"]])[0][0];
  if ((sPage === "main" || isGPage(sPage)) && sGrid()) {
    // exactly the home screen's icons – same size, same place, 4 per page, swipe left/right
    // "Display" opens a second row of big icons (screen, background, icons, VU, clock, language)
    const D = isGPage(sPage), tiles = D ? G_TILES[sPage.slice(2)] : S_TILES;
    if (sGrid.pg !== sPage) { sGrid.pg = sPage; sGrid.pos = 0; }
    body.innerHTML = `<div class="ih sg-ih"><div class="ih-bar sg-bar"><button class="icon" id="sg-back" aria-label="Back"><i data-ic="back"></i></button><b>${esc(t(D ? T[sPage] : "Settings"))}</b></div>
      <div class="ih-row sg-row" id="sg-row">${tiles.map(([pg, icn, lab]) =>
        `<button class="ih-ap" data-page="${pg}" style="--c:${S_TCOL[pg]}"><span class="ih-ic">${ic(icn)}</span><span class="ih-l">${esc(t(lab))}</span></button>`).join("")}</div>
      <div class="ih-dots" id="sg-dots"></div></div>`;
    paintIcons(body);
    $("#sg-back").onclick = () => (D ? openSettings("main") : closeSettings());
    const r = $("#sg-row");
    r.addEventListener("scroll", () => requestAnimationFrame(sgDots), { passive: true });
    if (sGrid.pos) r.scrollLeft = sGrid.pos;
    r.addEventListener("pointerdown", () => (sGrid.pos = r.scrollLeft));     // back to the same page of icons
    dragRow(r);
    sgDots();
    quick("api/wifi/status").then((w) => { if (my === sSeq) foot.textContent = `One™ Audio Player · Version ${INFO.version || ""} · ${w.ip || ""}`; });
  } else if (sPage === "main") {
    const [aud, wifi, disp] = await Promise.all([quick("api/audio"), quick("api/wifi/status"), quick("api/display")]);
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const sv = CFG.services || {};
    body.innerHTML = `<div class="s-grid">
      ${item("audio", "dac", "Audio output", (dacUnset(aud.config) ? t("Not chosen yet") : aud.hat || (aud.card || {}).name || "Not found") + " · " + ({ hardware: "hardware volume", software: "software volume", fixed: "fixed volume" }[(aud.config || {}).volume] || ""))}
      ${item("display", "screen", "Display", (disp.width ? disp.width + "×" + disp.height + " · " : "") + "layout " + ((CFG.display || {}).layout || "auto"))}
      ${item("wifi", "wifi", "Wi-Fi", wifi.ethernet ? "Cable connected" : wifi.radio === false ? "Off" : wifi.ssid ? wifi.ssid + " · connected" : "Not connected")}
      ${item("clock", "clock", "Always on", CFG.clock.enabled ? `After ${Math.round(CFG.clock.idle_seconds / 60)} min without music` : "Off")}
      ${item("vu", "knob", "VU meters", CFG.clock.vu ? `While music plays · after ${(CFG.clock.vu_after || 60) < 60 ? (CFG.clock.vu_after || 60) + " s" : Math.round((CFG.clock.vu_after || 60) / 60) + " min"}` : "Off")}
      ${item("weather", "sun", "Weather location", (CFG.weather.city && CFG.weather.city !== "auto") ? CFG.weather.city : t("Not set"))}
      ${item("folders", "folder", "Music folders", "USB · network shares")}
      ${item("services", "airplay", "Streaming & Bluetooth", ["airplay", "upnp", "bluetooth"].filter((k) => sv[k] !== false).map((k) => ({ airplay: "AirPlay 2", upnp: "Tidal · Qobuz", bluetooth: "Bluetooth" }[k])).join(", ") || "All off")}
      ${item("radio", "radio", "Radio stations", "Add, sort, remove")}
      ${PLUG.filter((p) => !p.hidden).map((p) => item(p.key, p.icon, p.title, p.sub)).join("")}
      ${item("light", "bulb", "Ambient light", (CFG.light || {}).enabled ? "LED strip · " + ({ cover: "colour of the cover", color: "one colour" }[(CFG.light || {}).mode] || "on") : "LED strip off")}
      ${item("extras", "plug", "Accessories", t("Rotary encoder") + " · " + t("OLED display"))}
      ${item("system", "update", "System & updates", CFG.device_name + " · Version " + (INFO.version || "") + (INFO.update ? " · " + t("New version") + " " + INFO.update : ""))}
      ${item("help", "help", "Help & support", "Problems · ideas · support the project")}
      ${item("legal", "info", "About & legal", "Imprint · privacy · licences")}
    </div>`;
    foot.textContent = `One™ Audio Player · Version ${INFO.version || ""} · ${wifi.ip || ""} · Open on your phone: http://${location.hostname === "localhost" ? (wifi.ip || "") : location.host}`;
  } else if (sPage === "audio") {
    const a = await api("api/audio"), c = a.config;
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const card = a.hat || (a.card || {}).name || t("No sound card found"), dn = (a.dacs.find((x) => x.id === c.dac) || {}).name || t("Not chosen yet"), noDac = c.dac === "auto" || !c.dac;
    body.innerHTML = sPage1(
      sGrp("Sound card",
        sVal("In use", dacUnset(c) ? "" : a.card ? "ALSA " + a.card.index + " · " + (a.mixer ? t("Volume control") + ": " + a.mixer : t("No hardware volume")) : "Check the DAC is seated properly", dacUnset(c) ? t("Not chosen yet") : card)
        + sSeg("Output", "", "type", [["hat", "DAC HAT", "dac"], ["usb", "USB DAC", "usb"], ["hdmi", "HDMI", "screen"]], c.type)
        + `<div id="dac-box" ${c.type === "hat" ? "" : "hidden"}><button class="sx-r sx-pk in" aria-expanded="${noDac}"><span class="sx-l"><b>${esc(t("Which DAC HAT?"))}</b><small>${esc(t("Changing it needs a restart (about 30 seconds)."))}</small></span><span class="sx-x"><span class="sx-v">${esc(dn)}</span>${ic("chev", "chev")}</span></button>
          <div class="sx-more" ${noDac ? "" : "hidden"}><div class="radio-list">${a.dacs.map((d) => `<button data-dac="${d.id}" class="${d.id === c.dac ? "on" : ""}"><span class="o"></span><span class="t">${esc(d.name)}</span><span class="x">${esc(d.note)}</span></button>`).join("")}</div></div></div>`)
      + sGrp("Sound quality",
        sSeg("Volume control", "Fixed 100%: when your amplifier controls the volume", "volume", [["hardware", "Hardware"], ["software", "Software"], ["fixed", "Fixed 100%"]], c.volume)
        + sSeg("Sample rate", "Bit-perfect: every song as it was recorded", "rate", [["bitperfect", "Bit-perfect"], ["96k", "96 kHz"], ["48k", "48 kHz"]], c.rate)
        + sTgSeg("Pop-free mode", "No click between songs; everything is played at 48 kHz. For amplifier boards.", "steady", a.steady, "true", "false")
        + sBtn("Test tone", "Plays a short tone", "a-test", "Play", "vol"))
      + (S.linein ? (() => { const L = CFG.linein || {}, o = [[-6, "−6 dB"], [0, "0 dB"], [6, "+6 dB"], [12, "+12 dB"], [18, "+18 dB"]];
        return sGrp("Turntable", sSeg("Input gain", "", "lg_phono", o, String(L.gain_phono ?? 6))
          + sTgSeg("Song recognition", "", "lrec", !!L.recognize, "true", "false")
          + sWide(`<p class="note" id="lrec-note">${esc(t("Shows the title and cover of the record that is playing. Uses the unofficial Shazam service (experimental) – it may stop working at any time."))}</p>`)); })() : "")
      + `<div class="sx-bar" id="a-bar" hidden><span>${esc(t("Not saved yet"))}</span><button class="pill solid" id="a-apply">${esc(t("Apply"))}</button></div>`);
    const sel = { type: c.type, dac: c.dac, volume: c.volume, rate: c.rate, steady: !!a.steady };
    // with the pop-free mode everything is played at 48 kHz: "Bit-perfect" and 96 kHz are gone then (the choice comes back with "Off")
    const rateShow = () => $$('[data-seg="rate"] button', body).forEach((b) => { const v = b.dataset.v; b.hidden = sel.steady && v !== "48k"; b.classList.toggle("on", v === (sel.steady ? "48k" : sel.rate)); });
    rateShow();
    bindSeg(body, (k, v) => {
      if (k === "rate" && sel.steady) return rateShow();
      if (k === "lrec") { const on = v === "true"; CFG.linein = Object.assign({}, CFG.linein, { recognize: on }); post("api/linein/recognize", { on }).then(lrecNote).catch((e) => toast(e.message)); return; }
      if (k === "lg_phono" || k === "lg_aux") { const kind = k.slice(3), db = +v; CFG.linein = Object.assign({}, CFG.linein, { ["gain_" + kind]: db }); post("api/linein/gain", { kind, db }).catch((e) => toast(e.message)); return; }
      $("#a-bar").hidden = false;
      sel[k] = k === "steady" ? v === "true" : v; if (k === "steady") rateShow(); if (k === "type") $("#dac-box").hidden = v !== "hat"; });
    $$("[data-dac]", body).forEach((b) => b.onclick = () => { sel.dac = b.dataset.dac; $("#a-bar").hidden = false; $$("[data-dac]", body).forEach((x) => x.classList.toggle("on", x === b)); });
    $("#a-test").onclick = () => post("api/audio/test").then(() => toast("Playing a short test tone…"));
    if ($("#lrec-note")) post("api/linein/recognize/status").then(lrecNote).catch(() => {});
    $("#a-apply").onclick = async () => {
      if (sel.type === "hat" && (sel.dac === "auto" || !sel.dac)) { toast("Choose your DAC first"); $("#dac-box").scrollIntoView({ block: "start", behavior: "smooth" }); return; }
      try {
        const r = await post("api/audio", sel);
        if (r.restart) { if (await confirmBox("The new DAC needs a restart. Restart now?", "Restart")) { await post("api/system/reboot"); toast("Restarting…"); } }
        else toast("Saved");
        $("#a-bar").hidden = true;
      } catch (e) { toast(e.message); }
    };
  } else if (sPage === "display") {
    const d = await api("api/display"), c = CFG.display;
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const lay = document.documentElement.className.match(/L-(\w+)/)?.[1] || "";
    const res = d.width ? d.width + " × " + d.height : innerWidth + " × " + innerHeight;
    body.innerHTML = sPage1(
      sGrp("Screen",
        sVal("This screen", "", res + " · " + t(lay))
        + sSeg("Layout", "“Auto” takes it from the shape of the screen", "layout", [["auto", "Auto"], ["ultra", "Ultrawide"], ["wide", "Wide"], ["square", "Square"], ["portrait", "Portrait"]], c.layout)
        + sSeg("Rotation", "Only when chosen here on the device", "rotation", [[0, "0°"], [90, "90°"], [180, "180°"], [270, "270°"]], c.rotation)
        + (isSM5() ? "" : sRow("Brightness", "", `<div id="pic"><p class="note">Checking what the screen supports…</p></div>`)))
      + sGrp("Menus",
        sSeg("Appearance", "", "theme", [["dark", "Dark"], ["light", "Light"]], c.theme === "light" ? "light" : "dark")
        + sSeg("Text size", "", "text", [["normal", "Normal"], ["large", "Large"]], c.text === "large" ? "large" : "normal")
        + sSeg("Library grid", "", "grid", [["l", "Large (4 × 1)"], ["n", "Normal (5 × 2)"], ["s", "Small (8 × 3)"]], ["n", "s"].includes(c.grid) ? c.grid : "l"))
      + sGrp("Icon style", sWide(pickH("", "ih_style", IS_OPTS, icColour(), (v) => `thumbs/ic-${v}.jpg?v=532`), "is-in"))
      + sGrp("Player",
        sTgSeg("Cover in the background", "", "ambient", ambMode() !== "off", "soft", "off")
        + sTgSeg("Animated background", "", "anim", c.anim !== false, "true", "false")
        + sSeg("Spectrum follows", "", "vis_tap", [["mpd", "Own music & radio"], ["all", "Every source"]], c.vis_tap === "mpd" ? "mpd" : "all"))
      + sGrp("Power supply",
        sTgSeg("Undervoltage warning", "", "pwr_warn", c.pwr_warn !== false, "true", "false")));
    renderPicture();
    bindPick(body, async (k, v) => { c[k] = v; applyLayout(); await post("api/config", { display: CFG.display }).catch((e) => toast(e.message)); });
    const bgSeg = $("[data-seg=bg]", body); if (bgSeg) bgSeg.classList.add("wrap");
    bindSeg(body, async (k, v) => {
      CFG.display[k] = k === "rotation" ? +v : (k === "anim" || k === "logo" || k === "pwr_warn") ? v === "true" : v;
      if (k === "logo") { applyLayout(); renderPlayer(); }
      if (k.startsWith("pwr_")) powerTick();
      if (k === "anim") post("api/light", { anim: v === "true" }).catch(() => {});      // the LED strip moves with it
      if (k === "ambient") { const u = ambUrl; ambUrl = undefined; setAmbient(v !== "off" ? (u || (curArt && !curArt.endsWith("|L") ? curArt : null)) : null); }
      if (KIOSK || k !== "rotation") applyLayout();
      if (k === "home") { renderSettings(); }
      if (k === "grid") applyGrid();
      if (k === "player_look") specSync();
      await post("api/config", { display: CFG.display }).catch((e) => toast(e.message));
      renderSettings();
    });
  } else if (sPage === "icons") {
    // real pictures of every background / icon style – tap one to use it
    body.innerHTML = pickH("", "ih_style", IS_OPTS, icColour(), (v) => `thumbs/ic-${v}.jpg?v=532`);
    bindPick(body, async (k, v) => { CFG.display[k] = v; applyLayout(); await post("api/config", { display: CFG.display }).catch((e) => toast(e.message)); });
  } else if (sPage === "wifi") {
    const st = await api("api/wifi/status");
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const on = st.radio !== false;
    body.innerHTML = sPage1(
      sGrp("", sRow("Wi-Fi", on ? "Switch off if it disturbs the touch screen or you use a cable" : "Wi-Fi is switched off", `<button class="toggle ${on ? "on" : ""}" id="w-radio" aria-label="Wi-Fi" aria-pressed="${on}"></button>`, "in")
        + (on ? sVal("Now", st.ip || "", st.ethernet ? t("Cable") : st.ssid || t("Not connected")) : sWide(`<p class="note">${esc(t("Without Wi-Fi (and no cable) phones and the web page cannot reach the player; streaming radio stops. Bluetooth and USB music still work."))}</p>`)))
      + (on ? sGrp("Networks", sWide(`<div id="s-wifi" class="wifi-list"><div class="note">Searching…</div></div>`) + sBtn("Look for networks again", "", "w-scan", "Scan", "refresh")) : ""));
    $("#w-radio").onclick = async () => {
      if (on && !st.ethernet && !await confirmBox(t("Switch Wi-Fi off? You can switch it back on here on the touch screen."), t("Switch off"), true)) return;
      try { await post("api/wifi/radio", { on: !on }); CFG.setup_done = true; INFO.wifi = Object.assign(INFO.wifi || {}, { radio: !on }); toast(t(on ? "Wi-Fi off" : "Wi-Fi on – connecting…")); } catch (e) { toast(e.message); }
      setTimeout(renderSettings, on ? 300 : 4000);
    };
    if (on) {
      const load = async () => { const nets = await api("api/wifi/scan"); $("#s-wifi").innerHTML = wifiRows(nets); bindWifiRows($("#s-wifi"), nets, true); };
      $("#w-scan").onclick = load; load();
    }
  } else if (sPage === "lang") {
    body.innerHTML = `<div class="lang-wrap"><div class="lang-grid">${I18N.known.map(([c, n]) => `<button class="pill lang-pill${c === I18N.lang ? " on" : ""}" data-lang="${c}">${n}</button>`).join("")}</div></div>`;
    body.querySelectorAll("[data-lang]").forEach((b) => (b.onclick = async () => { await chooseLang(b.dataset.lang); renderSettings(); }));
  } else if (sPage === "clock") {
    const c = CFG.clock;
    body.innerHTML = sPage1(
      sGrp("", sTg("Clock and weather screen", "Shows when no music has played for a while", "clock_enabled", c.enabled)
        + sSeg("Start after", "", "idle_seconds", [[60, "1 min"], [120, "2 min"], [300, "5 min"], [900, "15 min"]], c.idle_seconds)
        + sSeg("Time format", "", "clock_24h", [["true", "24 hour"], ["false", "12 hour"]], String(c.clock_24h))
        + (isSM5() ? "" : sSeg("Dim the screen", "On screens with DDC/CI brightness control", "brightness", [["off", "Don’t dim"], [1, "Very dark"], [10, "Dark"], [30, "Medium"]], c.dim ? c.brightness : "off")))
      + sGrp("Style", sWide(pickH("", "style", [["classic", "Classic"], ["minimal", "Minimal"], ["analog", "Analog"], ["gold", "Gold"]], !["minimal", "analog", "gold"].includes(c.style) ? "classic" : c.style, (v) => `thumbs/clk-${v}${thumbSM()}.jpg?v=807`))
        + sBtn("Preview", "Touch the screen to leave.", "c-preview", "Preview", "clock"))
      + sGrp("Automatic",
        sSeg("Switch to the player while music plays", "", "auto_player", [[0, "Off"], [10, "10 s"], [30, "30 s"], [60, "1 min"]], +c.auto_player || 0)
        + (smallScr() ? "" : sSeg("Standby when nothing plays", "Standby: the screen, the LEDs and the sound go off. A touch, the knob or music from your phone wakes the player.", "standby_min", [[0, "Never"], [15, "15 min"], [30, "30 min"], [60, "1 h"], [120, "2 h"]], +c.standby_min || 0))));
    $("#c-preview").onclick = () => { closeSettings(); wLoaded = 0; saverPreview = true; saverOn = true; saverIn(); };
    $("[data-svc=clock_enabled]").onclick = async (e) => { c.enabled = !c.enabled; e.currentTarget.classList.toggle("on", c.enabled); await post("api/config", { clock: c }); };
    bindPick(body, async (k, v) => { c.style = v; await post("api/config", { clock: c }).catch((e) => toast(e.message)); renderSettings(); });
    bindSeg(body, async (k, v) => {
      if (k === "brightness") { c.dim = v !== "off"; if (c.dim) c.brightness = +v; } else if (k === "clock_24h") c.clock_24h = v === "true"; else if (k === "style") c.style = v; else c[k] = +v;
      await post("api/config", { clock: c }).catch((e) => toast(e.message));
      if (k === "style") renderSettings();
    });
  } else if (sPage === "vu") {
    const c = CFG.clock;
    body.innerHTML = sPage1(
      sGrp("", sTg("VU meters", "On the screen while music plays. Switching it on restarts the music player once.", "clock_vu", !!c.vu)
        + sSeg("Start after", "", "vu_after", [[15, "15 s"], [30, "30 s"], [60, "1 min"], [120, "2 min"], [300, "5 min"]], c.vu_after || 60)
        + sBtn("Preview", "On the VU screen: swipe left or right to switch the look, tap to go back.", "vu-preview", "Preview", "knob"))
      + sGrp("Meters", sWide(pickH("", "vu_look", VU_LOOKS.filter((l) => !l[0].startsWith("sp-")), vuStyle(), (v) => `thumbs/vu-${v}${thumbSM()}.jpg`), "pk6"))
      + sGrp("Spectrum", sWide(pickH("", "vu_look2", VU_LOOKS.filter((l) => l[0].startsWith("sp-")), vuStyle(), (v) => `thumbs/vu-${v}${thumbSM()}.jpg`), "pk6")));
    $("#vu-preview").onclick = () => { closeSettings(); VU.preview = true; showVU(true); };
    $("[data-svc=clock_vu]").onclick = async (e) => {
      c.vu = !c.vu; e.currentTarget.classList.toggle("on", c.vu);
      if (!c.vu) showVU(false);
      await post("api/config", { clock: c }).catch((err) => toast(err.message));
    };
    bindPick(body, async (k, v) => {
      c.vu_look = v; _lv = null;
      $$(".pick", body).forEach((x) => x.classList.toggle("on", x.dataset.v === v));   // one choice across both rows
      await post("api/config", { clock: c }).catch((e) => toast(e.message));
    });
    bindSeg(body, async (k, v) => {
      c[k] = k === "vu_look" ? v : +v; _lv = null;
      await post("api/config", { clock: c }).catch((e) => toast(e.message));
      if (k === "vu_look") renderSettings();
    });
  } else if (sPage === "weather") {
    const w = CFG.weather;
    const own = !!w.city && w.city !== "auto";
    body.innerHTML = sPage1(sGrp("", sTg("Show the weather", "On the Always on screen", "weather_enabled", w.enabled !== false)
      + `<div id="w-city" class="wpage">${sRow("Town", "Weather data: Open-Meteo.", `<div class="sx-two"><input class="s-input" id="w-in" value="${esc(own ? w.city : "")}" placeholder="e.g. Berlin" autocomplete="off" spellcheck="false"><button class="pill solid" id="w-save">${esc(t("Save"))}</button></div><div class="sug" id="w-sug" hidden></div>`)}</div>`));
    $("[data-svc=weather_enabled]").onclick = async (e) => { w.enabled = w.enabled === false; e.currentTarget.classList.toggle("on", w.enabled); await post("api/config", { weather: w }); wLoaded = 0; };
    const wsave = async (x) => { w.city = x ? x.name : $("#w-in").value.trim(); w.latitude = x ? x.lat : null; w.longitude = x ? x.lon : null; await post("api/config", { weather: w }); wLoaded = 0; toast("Saved"); };
    const wp = cityPicker($("#w-in"), $("#w-sug"), (x) => wsave(x));
    $("#w-save").onclick = () => wsave(wp.picked);
  } else if (sPage === "folders") {
    const [fl, sh] = await Promise.all([api("api/folders"), api("api/share").catch(() => null)]);
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const share = sh && sh.installed ? sGrp("Copy music from your computer",
        sRow("Music share", "Open the address below on your computer and drop your music into it.", `<button class="toggle ${sh.on ? "on" : ""}" id="sh-tg" aria-label="Music share" aria-pressed="${sh.on}"></button>`, "in")
        + `<div id="sh-info" style="${sh.on ? "" : "display:none"}">${sVal("Windows", "", sh.win)}${sVal("Mac", "", sh.mac)}
          ${sRow(t("User") + " · " + t("Password"), "", `<span class="sx-v">${esc(sh.user)} · <span id="sh-pw">${esc(sh.password)}</span></span>`, "in")}
          ${sRow("Change password", "", `<div class="btns"><button class="pill" id="sh-chg">${esc(t("Change"))}</button><button class="pill" id="sh-diag">${esc(t("Check"))}</button></div>`)}
          <pre id="sh-out" class="note sx-w" style="white-space:pre-wrap;font-size:12px;max-height:30vh;overflow:auto;display:none"></pre></div>`) : "";
    body.innerHTML = sPage1(
      sGrp("Folders", (fl.map((f) => sRow(f.name.replace(/^(nas|usb)-/, ""), t(f.kind === "usb" ? "USB stick" : f.kind === "network" ? "Network share" : "On the SD card") + (f.ok ? "" : " · " + t("not reachable")),
          f.kind === "network" ? `<button class="icon sm" data-rm="${esc(f.name)}" aria-label="Remove">${ic("trash")}</button>` : `<span class="sx-i">${ic(f.kind === "usb" ? "usb" : "folder")}</span>`, "in")).join("")
          || sWide('<p class="note">No folders yet. Plug in a USB stick, or add a network share.</p>'))
        + sBtn("Rescan library", "New music is found by the player by itself, it can take a minute.", "f-scan", "Scan", "refresh")
        + `<button class="sx-r in" id="f-fm"><span class="sx-l"><b>${esc(t("File manager"))}</b></span><span class="sx-x">${ic("chev", "chev")}</span></button>`)
      + share
      + sGrp("Add a network share (NAS / PC)",
        sIn("Server", "", "f-srv", 'placeholder="192.168.1.20"') + sIn("Share", "", "f-shr", 'placeholder="Music"')
        + sIn("User", "leave empty for guest", "f-usr") + sIn("Password", "", "f-pw", 'type="password"')
        + sRow("", "", `<button class="pill solid" id="f-add">${esc(t("Add share"))}</button>`, "in")));
    if (sh && sh.installed) {
      $("#sh-tg").onclick = async () => { const on = !$("#sh-tg").classList.contains("on"); $("#sh-tg").classList.toggle("on", on); $("#sh-info").style.display = on ? "" : "none"; await post("api/share", { on }).catch((e) => toast(e.message)); };
      $("#sh-diag").onclick = async () => { const o = $("#sh-out"); o.style.display = ""; o.textContent = "…"; try { o.textContent = (await api("api/share/diag")).text; } catch (e) { o.textContent = e.message; } };
      $("#sh-chg").onclick = () => {
        $("#sh-chg").parentNode.innerHTML = `<input class="s-input" id="sh-new" placeholder="${esc(t("New password"))}" autocomplete="off" spellcheck="false" style="margin-right:8px"><button class="pill solid" id="sh-save">${esc(t("Save"))}</button>`;
        $("#sh-save").onclick = async () => { try { const r = await post("api/share", { password: $("#sh-new").value }); $("#sh-pw").textContent = r.password; renderSettings(); toast("Saved"); } catch (e) { toast(e.message); } };
        $("#sh-new").focus();
      };
    }
    $("#f-fm").onclick = () => { fmPath = ""; fmMode = ""; fmSel.clear(); openSettings("files"); };
    $("#f-scan").onclick = () => post("api/library/update").then(() => { ALBUMS = null; toast("Scanning your music…"); });
    $("#f-add").onclick = async () => { try { await post("api/folders/add", { server: $("#f-srv").value, share: $("#f-shr").value, user: $("#f-usr").value, password: $("#f-pw").value }); ALBUMS = null; toast("Share added. Scanning…"); renderSettings(); } catch (e) { toast(e.message); } };
    $$("[data-rm]", body).forEach((b) => b.onclick = async () => { if (await confirmBox("Remove this share?", "Remove", true)) { await post("api/folders/remove", { name: b.dataset.rm }); renderSettings(); } });
  } else if (sPage === "files") {
    await fmRender(body, my);
  } else if (sPage === "services") {
    const sv = CFG.services || {};
    body.innerHTML = sPage1(sGrp("", sTg("AirPlay 2", "Play from iPhone, iPad and Mac. Several rooms at once and the Home app.", "airplay", sv.airplay !== false)
      + sTg("Tidal · Qobuz (UPnP)", "Stream in full quality from mConnect or BubbleUPnP on your phone.", "upnp", sv.upnp !== false)
      + sTg("Bluetooth", S.bt_connected ? t("Connected") + ": " + S.bt_connected : "Any device can connect and play.", "bluetooth", sv.bluetooth !== false))
      + `<p class="note sx-n">When one starts playing, whatever else was playing pauses automatically. AirPlay support is an independent, unofficial receiver (not certified by Apple).</p>`);
    $$("[data-svc]", body).forEach((b) => b.onclick = async () => {
      const k = b.dataset.svc, on = !b.classList.contains("on");
      b.classList.toggle("on", on); CFG.services[k] = on;
      await post("api/services", { key: k, on }).catch((e) => toast(e.message));
    });
    // AirPlay 2 only; a player that does not have it yet builds it by itself – this line tells how far it is
    const ap2Poll = async () => {
      clearTimeout(window._ap2T);
      if (sPage !== "services" || !settingsOpen) return;
      let st = null; try { st = await api("api/airplay2"); } catch (_) {}
      const el = $('#s-body [data-svc="airplay"]')?.closest(".sx-r")?.querySelector("small"); if (!el || !st) return;
      const ins = st.install || {}, on = (CFG.services || {}).airplay !== false;
      el.textContent = st.installed || !on ? t("Play from iPhone, iPad and Mac. Several rooms at once and the Home app.")
        : ins.state === "running" ? t("Being set up in the background (once, 10–15 minutes). Until then AirPlay works as before.") + " " + (ins.msg || "")
        : t("Not set up yet, it needs the internet once. Until then AirPlay works as before.") + (ins.state === "error" ? " · " + (ins.msg || "") : "");
      if (!st.installed) window._ap2T = setTimeout(ap2Poll, 4000);
    };
    ap2Poll();
  } else if (plugOf(sPage)) {
    await plugOf(sPage).settings(body);
  } else if (sPage === "radio") {
    // two clear parts – your stations, and adding new ones (country chips, a search line, then results)
    const lst = await api("api/stations");
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const tab = window._rTab || (lst.length ? "mine" : "add");
    let saved = ""; try { saved = localStorage.getItem("uw-rcc") || ""; } catch (_) {}
    let dn = null; try { dn = new Intl.DisplayNames([I18N.loc || "en"], { type: "region" }); } catch (_) {}
    const cn = (c) => (dn && dn.of(c)) || c;
    const flag = (c) => String.fromCodePoint(...[...c].map((x) => 0x1F1E6 + x.charCodeAt(0) - 65));
    const own = (CFG.country || saved || (I18N.loc || "").split("-").pop().slice(0, 2) || "GB").toUpperCase();
    const ccs = [own].concat(R_CC.filter((c) => c !== own).sort((x, y) => cn(x).localeCompare(cn(y))));
    const cc0 = saved || "";
    const logo = (u) => u && /^https?:|^api\//.test(u) ? `<img src="${esc(u)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : "";
    body.innerHTML = `<div class="r-tabs"><button class="${tab === "mine" ? "on" : ""}" data-rt="mine">${esc(t("My stations"))} <small>${lst.length}</small></button><button class="${tab === "add" ? "on" : ""}" data-rt="add">${ic("plus")}${esc(t("Add stations"))}</button><button class="${tab === "url" ? "on" : ""}" data-rt="url">${ic("link")}${esc(t("Add by URL"))}</button></div>`
      + (tab === "url" ? `<div class="r-urlp">
        <label class="field"><span class="cap">${esc(t("Station name"))}</span><input class="s-input" id="r-name" placeholder="${esc(t("e.g. My favourite radio"))}" autocomplete="off"></label>
        <label class="field"><span class="cap">${esc(t("Stream address (URL)"))}</span><input class="s-input" id="r-url" placeholder="http://… or https://…" autocomplete="off" spellcheck="false" inputmode="url"></label>
        <div class="btns"><button class="pill solid" id="r-add">${ic("plus")}${esc(t("Add station"))}</button></div>
        <p class="note">Every station is checked first: only streams that really play get added. Logos are found automatically. Playlist links (.m3u, .pls) work too.</p></div>`
      : tab === "mine" ? `<div class="r-mine">${lst.map((s) => `<div class="r-card"><span class="th r-fav">${logo(s.logo)}${ic("radio")}</span><span class="tx"><b>${esc(s.name)}</b><small>${esc([s.genre, s.country].filter(Boolean).join(" · "))}</small></span>
        <span class="r-mv"><button class="icon sm" data-mv="${s.id}|-1" aria-label="Up">${ic("up")}</button><button class="icon sm" data-mv="${s.id}|1" aria-label="Down">${ic("down")}</button></span>
        <button class="icon sm r-del" data-del="${s.id}" aria-label="Remove">${ic("trash")}</button></div>`).join("") || `<p class="note">${esc(t("No stations yet."))}</p>`}</div>`
      : `<div class="r-add">
        <div class="r-chips" id="r-chips"><button class="r-chip r-sbtn" id="r-sbtn" aria-label="Search">${ic("search")}</button><button class="r-chip ${cc0 ? "" : "on"}" data-cc="">${ic("globe")}${esc(t("All"))}</button>${ccs.map((c) => `<button class="r-chip ${c === cc0 ? "on" : ""}" data-cc="${c}"><img class="r-flag" src="flags/${c}.png" alt="" onerror="this.remove()">${esc(cn(c))}</button>`).join("")}</div>
        <div class="r-find"><input class="s-input" id="r-q" placeholder="${esc(t("Station name, e.g. Jazz FM"))}" autocomplete="off" spellcheck="false"><button class="pill solid" id="r-go">${ic("search")}${esc(t("Search"))}</button></div>
        <div id="r-res" class="r-res"></div>
      </div>`);
    $$("[data-rt]", body).forEach((b) => b.onclick = () => { window._rTab = b.dataset.rt; renderSettings(); });
    // move a station up or down – right away on screen, then saved
    $$("[data-mv]", body).forEach((b) => b.onclick = () => {
      const [id, d] = b.dataset.mv.split("|"), card = b.closest(".r-card"), sib = +d < 0 ? card.previousElementSibling : card.nextElementSibling;
      if (!sib) return;
      if (+d < 0) card.parentNode.insertBefore(card, sib); else card.parentNode.insertBefore(sib, card);
      card.classList.remove("r-moved"); void card.offsetWidth; card.classList.add("r-moved");
      post("api/stations/move", { id, delta: +d }).catch((e) => toast(e.message));
    });
    const bump = () => { const c = $("[data-rt=mine] small", body); if (c) c.textContent = +c.textContent + 1; };   // the count goes up at once
    $$("[data-del]", body).forEach((b) => b.onclick = async () => { if (await confirmBox("Remove this station?", "Remove", true)) { await post("api/stations/remove", { id: b.dataset.del }); renderSettings(); } });
    if (tab === "url") {
      $("#r-add").onclick = async () => {
        const o = { name: $("#r-name").value.trim(), url: $("#r-url").value.trim() };
        if (!o.url) { toast(t("Type the stream address.")); return; }
        toast("Checking the stream…");
        try { await post("api/stations/add", o); toast("Added: " + (o.name || o.url)); bump(); $("#r-name").value = ""; $("#r-url").value = ""; }
        catch (e) { toast(e.message); }
      };
    }
    if (tab === "add") {
      const norm = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]+/g, "");
      const have = new Set(lst.map((s) => norm(s.name)));
      let cc = cc0, rSeq = 0;
      const add = async (o, btn) => {
        if (btn) { btn.disabled = true; btn.classList.add("busy"); }
        toast("Checking the stream…");
        try { await post("api/stations/add", o); toast("Added: " + o.name); bump(); have.add(norm(o.name)); if (btn) btn.outerHTML = `<span class="r-got">${ic("check")}</span>`; }
        catch (e) { toast(e.message); if (btn) { btn.disabled = false; btn.classList.remove("busy"); } }
      };
      $("#r-q").value = window._rQ || "";
      const find = async () => {
        const q = $("#r-q").value.trim(), my2 = ++rSeq;
        window._rQ = q;
        try { localStorage.setItem("uw-rcc", cc); } catch (_) {}
        if (!cc && !q) { $("#r-res").innerHTML = `<p class="note">${esc(t("Pick a country to see its most listened stations, or type a name."))}</p>`; return; }
        $("#r-res").innerHTML = `<p class="note">${esc(t("Searching…"))}</p>`;
        const res = await api("api/stations/search?q=" + encodeURIComponent(q) + "&country=" + cc).catch(() => []);
        if (my2 !== rSeq) return;
        $("#r-res").innerHTML = res.map((r, i) => { const got = have.has(norm(r.name));
          return `<div class="r-card"><button class="th r-fav r-pv" data-pv="${i}" aria-label="Listen">${logo(r.favicon)}${ic("radio")}<i class="r-pvi">${ic("play")}</i></button><span class="tx"><b>${esc(r.name)}</b><small>${esc([r.genre.split(",").slice(0, 2).join(", "), r.bitrate ? r.bitrate + " kbps" : ""].filter(Boolean).join(" · "))}</small></span>${got ? `<span class="r-got">${ic("check")}</span>` : `<button class="r-plus" data-add="${i}" aria-label="Add">${ic("plus")}</button>`}</div>`; }).join("") || `<p class="note">${esc(t("Nothing found."))}</p>`;
        $$("[data-add]", $("#r-res")).forEach((b) => b.onclick = () => add(res[+b.dataset.add], b));
        // tap the logo to listen first – again to stop
        $$("[data-pv]", $("#r-res")).forEach((b) => b.onclick = async () => {
          const on = b.classList.contains("on");
          $$("[data-pv]", $("#r-res")).forEach((x) => { x.classList.remove("on"); $(".r-pvi", x).innerHTML = ic("play"); });
          if (on) { post("api/cmd", { cmd: "stop" }).catch(() => {}); return; }
          b.classList.add("on"); $(".r-pvi", b).innerHTML = ic("pause");
          const r = res[+b.dataset.pv];
          try { await post("api/stations/preview", { url: r.url, name: r.name }); toast(t("5 s listen:") + " " + r.name);
            clearTimeout(window._rPvT); window._rPvT = setTimeout(() => { b.classList.remove("on"); const pi = $(".r-pvi", b); if (pi) pi.innerHTML = ic("play"); }, 5000); }
          catch (e) { toast(e.message); b.classList.remove("on"); $(".r-pvi", b).innerHTML = ic("play"); }
        });
      };
      $$("[data-cc]", body).forEach((b) => b.onclick = () => { cc = b.dataset.cc; $$("[data-cc]", body).forEach((x) => x.classList.toggle("on", x === b)); find(); });
      $("#r-go").onclick = find;
      $("#r-q").onkeydown = (e) => { if (e.key === "Enter") find(); };
      if (KIOSK && innerHeight <= 520) $(".r-add", body).classList.add("cmp");
      $("#r-sbtn").onclick = () => { const a = $(".r-add", body); a.classList.toggle("srch"); $("#r-sbtn").classList.toggle("on", a.classList.contains("srch")); if (a.classList.contains("srch")) $("#r-q").focus(); };
      if ($("#r-q").value) { $(".r-add", body).classList.add("srch"); $("#r-sbtn").classList.add("on"); }
      const on = $("#r-chips .r-chip.on"); if (on) on.scrollIntoView({ inline: "center", block: "nearest" });
      find();
    }
  } else if (sPage === "extras") {              // parts that not everybody has built in
    body.innerHTML = `<div class="s-grid">
      ${item("encoder", "knob", "Rotary encoder", (CFG.encoder || {}).enabled ? "On · " + ({ volume: "volume", track: "next / previous" }[(CFG.encoder || {}).turn] || "turn off") : "Off")}
      ${item("oled", "screen", "OLED display", (CFG.oled || {}).enabled ? "On · " + ({ spectrum: "spectrum", vu: "VU meter", none: "no animation" }[(CFG.oled || {}).anim] || "") : "Off")}
      </div>`;
  } else if (sPage === "encoder") {
    const d = await api("api/encoder"), e = Object.assign({}, d.config);
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const pinRow = (label, key, none) => sPickRow(label, "", key, (none ? [0] : []).concat(d.pins).map((p) => [p, p ? "GPIO " + p : "None"]), +e[key], "pin");
    const opts = (o) => Object.entries(o);
    body.innerHTML = sPage1(
      sGrp("", sTg("Use a rotary encoder", "EC11 or KY-040 on the GPIO pins", "enc_enabled", e.enabled)
        + sWide(`<p class="note" id="enc-st">${d.pending ? "Pins changed: restart to use them." : d.active ? "The encoder is working." : e.enabled ? "Waiting for the encoder… restart after wiring it." : ""}</p>`, "sx-st"))
      + sGrp("What it does",
        sSeg("Turning", "", "turn", opts(d.turn), e.turn)
        + sSeg("Volume per click", "", "step", [[1, "1%"], [2, "2%"], [3, "3%"], [5, "5%"]], e.step)
        + sPickRow("Push", "", "press", opts(d.press), e.press)
        + sPickRow("Hold (1 s)", "", "long", opts(d.press), e.long)
        + sSeg("Direction", "", "reverse", [["false", "Normal"], ["true", "Reversed"]], String(!!e.reverse))
        + sSeg("Clicks", "", "half", [["false", "1 step per click"], ["true", "Half steps (if it jumps 2)"]], String(!!e.half)))
      + sGrp("Wiring",
        ((d.clash || []).length ? sWide(`<p class="note warn">${esc(t("The amplifier board uses these pins itself:"))} GPIO ${d.clash.join(", ")}. ${esc(t("Move the encoder wires to free pins (e.g. GPIO 5, 6 and 13) and choose them here – until then the encoder is off."))}</p>`) : "")
        + pinRow("Pin A (CLK)", "pin_a") + pinRow("Pin B (DT)", "pin_b") + pinRow("Push button (SW)", "pin_sw", true)
        + sWide(`<p class="note">Wire the encoder’s middle pin (C) and one switch pin to GND (pin 9 or 14). With a KY-040 module also connect + to 3.3 V (pin 1), never 5 V. Free pins on the header: GPIO 23 = pin 16, GPIO 24 = pin 18, GPIO 17 = pin 11, GPIO 27 = pin 13, GPIO 22 = pin 15.</p>`)));
    const save = async (patch) => {
      try {
        const r = await post("api/encoder", patch); CFG.encoder = r.encoder;
        if (r.restart && await confirmBox("The new pins work after a restart. Restart now?", "Restart")) { await post("api/system/reboot"); toast("Restarting…"); }
        else if (r.restart) $("#enc-st").textContent = "Pins changed: restart to use them.";
      } catch (err) { toast(err.message); renderSettings(); }
    };
    $("[data-svc=enc_enabled]").onclick = (ev) => { e.enabled = !e.enabled; ev.currentTarget.classList.toggle("on", e.enabled); save({ enabled: e.enabled }); };
    $$("[data-pin]", body).forEach((row) => row.addEventListener("click", (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      $$("button", row).forEach((x) => x.classList.toggle("on", x === b));
      save({ [row.dataset.pin]: +b.dataset.v });
    }));
    bindSeg(body, (k, v) => save({ [k]: k === "step" ? +v : (k === "reverse" || k === "half") ? v === "true" : v }));
  } else if (sPage === "light") {
    const d = await api("api/light"), c = Object.assign({}, d.config);
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const sw = d.presets.map((h) => `<button class="lsw ${c.color === h ? "on" : ""}" data-col="${h}" style="--c:${h}" aria-label="${h}"></button>`).join("");
    body.innerHTML = sPage1(
      sGrp("", sTg("LED strip", "WS2812B / SK6812 · data on GPIO 10 (pin 19)", "l_en", c.enabled)
        + sRow("LED strip now", "", `<span class="sx-v" id="l-st">${d.pending ? "Restart to switch the strip on." : c.enabled ? (d.error ? "Problem: " + esc(d.error) : "Working") : "Off"}</span><span class="l-dot" id="l-dot" style="--c:${d.now}"></span>`, "in")
        + sSl("Brightness", "", "brightness", c.brightness, 1, 100, "%", "l-sl"))
      + sGrp("Colour",
        sSeg("Colour", "", "mode", [["cover", "From the cover"], ["color", "One colour"]], c.mode)
        + sRow(c.mode === "cover" ? "Colour when nothing plays" : "Which colour", "", `<div class="lsws">${sw}<button class="lsw pick" id="l-pick" style="--c:${c.color}" aria-label="Choose a colour">${ic("plus")}</button></div>`)
        + sSl("Colour strength", "", "sat", c.sat || 100, 20, 150, "%", "l-sat")
        + sTg("Two colours from the cover", "Main colour in the middle, the second colour at both ends. Off: one colour only", "l_dual", c.dual !== false)
        + sTg("Cover colour only on the player", "Elsewhere (home, library, settings) the strip dims to the base colour", "l_po", c.player_only !== false))
      + sGrp("Behaviour",
        sSeg("When nothing plays", "", "idle", [["dim", "Dim"], ["color", "Colour"], ["off", "Off"]], c.idle)
        + sSeg("Colour change", "", "speed", [["smooth", "Slow fade"], ["fast", "Quick"]], c.speed))
      + sGrp("Strip",
        sSl("Number of LEDs", "", "leds", Math.min(30, c.leds || 14), 1, 30, "", "l-n")
        + sRow("Active LEDs", "", `<div class="sx-sl"><div class="drng" id="l-rng"><div class="drng-fill"></div><i class="drng-h" data-h="a"></i><i class="drng-h" data-h="b"></i></div><b id="l-rv"></b></div>`)
        + sSeg("Colour order", "If red shows as green, change the colour order.", "order", [["GRB", "GRB (WS2812B)"], ["RGB", "RGB"], ["BRG", "BRG"]], c.order)
        + sBtn("Test", "Wiring: strip 5V → pin 2, GND → pin 6, DIN → 330 Ω → GPIO 10 (pin 19).", "l-test", "red · green · blue", "bulb"))
      + sGrp("Front LED",
        sTg("Front LED", "GPIO " + (d.front_pin || c.front_pin || 15) + " · " + t("the LED behind the MOSFET"), "l_front", c.front)
        + ((d.front_pins || []).length ? sPickRow("Front LED pin", "", "front_pin", d.front_pins.map((p) => [p, "GPIO " + p]), d.front_pin || (d.front_pins || [])[0]) : "")
        + ((d.amp_pins || []).length && !d.front_pin ? sWide(`<p class="note warn">${esc(t("The amplifier board uses GPIO 15 itself. Move the front LED's MOSFET wire to a free pin and choose it here."))}</p>`) : "")));
    const save = async (patch) => {
      try {
        const r = await post("api/light", patch); CFG.light = r.light;
        if (r.restart && await confirmBox("The LED strip works after a restart. Restart now?", "Restart")) { await post("api/system/reboot"); toast("Restarting…"); }
      } catch (err) { toast(err.message); }
    };
    $("[data-svc=l_en]").onclick = (ev) => { c.enabled = !c.enabled; ev.currentTarget.classList.toggle("on", c.enabled); save({ enabled: c.enabled }); };
    $("[data-svc=l_front]").onclick = (ev) => { c.front = !c.front; ev.currentTarget.classList.toggle("on", c.front); save({ front: c.front }); };
    bindSeg(body, (k, v) => { save({ [k]: (k === "leds" || k === "front_pin") ? +v : v }); if (k === "mode" || k === "front_pin") setTimeout(renderSettings, 300); });
    bindSliders($("#l-sl"), (k, v) => save({ brightness: v }));
    bindSliders($("#l-sat"), (k, v) => { c.sat = v; save({ sat: v }); });
    $("[data-svc=l_dual]").onclick = (ev) => { c.dual = c.dual === false; ev.currentTarget.classList.toggle("on", c.dual); save({ dual: c.dual }); };
    $("[data-svc=l_po]").onclick = (ev) => { c.player_only = c.player_only === false; ev.currentTarget.classList.toggle("on", c.player_only); save({ player_only: c.player_only }); };
    // active part of the strip: two handles on one slider, from LED a to LED b (max = number of LEDs)
    const rng = $("#l-rng");
    let rA = Math.max(1, c.first || 1), rB = c.last || c.leds || 14, rT;
    const rPaint = () => {
      const n = Math.max(1, Math.min(30, c.leds || 14)); rA = Math.min(Math.max(1, rA), n); rB = Math.min(Math.max(rA, rB), n);
      const pos = (v) => n === 1 ? 0 : (v - 1) / (n - 1) * 100;
      rng.querySelector('[data-h="a"]').style.left = pos(rA) + "%"; rng.querySelector('[data-h="b"]').style.left = pos(rB) + "%";
      const f = rng.querySelector(".drng-fill"); f.style.left = pos(rA) + "%"; f.style.width = (pos(rB) - pos(rA)) + "%";
      $("#l-rv").textContent = rA === rB ? `${rA}.` : `${rA}. – ${rB}.`;
    };
    const rSave = () => { clearTimeout(rT); rT = setTimeout(() => save({ first: rA, last: rB >= (c.leds || 14) ? 0 : rB }), 200); };
    let rDrag = null;
    const rVal = (ev) => { const b = rng.getBoundingClientRect(), n = Math.max(1, Math.min(30, c.leds || 14));
      return Math.round(Math.min(1, Math.max(0, (ev.clientX - b.left) / b.width)) * (n - 1)) + 1; };
    const rMove = (ev) => {
      if (!rDrag) return; const v = rVal(ev);
      if (rDrag === "a") rA = Math.min(v, rB); else rB = Math.max(v, rA);
      rPaint(); rSave();
    };
    rng.addEventListener("pointerdown", (ev) => {
      const v = rVal(ev);
      rDrag = v < rA ? "a" : v > rB ? "b" : (v - rA <= rB - v ? "a" : "b");
      if (rA === rB) rDrag = v <= rA ? "a" : "b";
      try { rng.setPointerCapture(ev.pointerId); } catch (_) {}
      rMove(ev);
    });
    rng.addEventListener("pointermove", rMove);
    const rEnd = () => { rDrag = null; };
    rng.addEventListener("pointerup", rEnd); rng.addEventListener("pointercancel", rEnd);
    rPaint();
    bindSliders($("#l-n"), (k, v) => { const wasEnd = rB >= (c.leds || 14); c.leds = v; if (wasEnd) rB = v; rPaint(); save({ leds: v, first: rA, last: rB >= v ? 0 : rB }); });
    const setCol = (h) => { c.color = h; $$(".lsw", body).forEach((x) => x.classList.toggle("on", x.dataset.col === h)); $(".lsw.pick").style.setProperty("--c", h); save({ color: h }); post("api/light/test", { color: h }).catch(() => {}); };
    $$(".lsw[data-col]", body).forEach((b) => b.onclick = () => setCol(b.dataset.col));
    $("#l-pick").onclick = () => colourPicker(c.color, setCol);
    $("#l-test").onclick = async () => { for (const h of ["#ff0000", "#00ff00", "#0000ff"]) { await post("api/light/test", { color: h }).catch(() => {}); await new Promise((r) => setTimeout(r, 1200)); } };
    clearInterval(window._lt); window._lt = setInterval(async () => {
      if (sPage !== "light" || !settingsOpen) return clearInterval(window._lt);
      try { const s2 = await api("api/light"); $("#l-dot") && $("#l-dot").style.setProperty("--c", s2.now); } catch (_) {}
    }, 1000);
  } else if (sPage === "oled") {
    const d = await api("api/oled"), c = Object.assign({}, d.config);
    if (my !== sSeq) return;          // a newer page was opened meanwhile
    const tg = (k, name, sub) => sTg(name, sub, "o_" + k, !!c[k]);
    const stat = !d.i2c ? "I2C is off – switch the display on and restart once."
      : d.found ? `Found at ${d.address || "0x3C"}` + (d.fps ? ` · ${Math.round(d.fps)} pictures a second` : "") + (d.error ? " · problem: " + esc(d.error) : "")
        + (d.restart || !d.fast ? " · Restart once to make the display faster." : "")
      : "No OLED found. Check the wiring: SDA → pin 3, SCL → pin 5, VCC → pin 1 (3.3 V), GND → pin 9.";
    body.innerHTML = sPage1(
      sGrp("", sTg("OLED display", "128×64 · SSD1309 / SSD1306 / SH1106 on I2C", "o_enabled", c.enabled !== false && c.enabled !== null)
        + sWide(`<div class="o-prev"><img id="o-img" src="api/oled/preview.png?t=${Date.now()}" alt="OLED preview"></div><p class="note" id="o-st">${esc(stat)}</p>`, "sx-o")
        + sSl("Brightness", "", "brightness", c.brightness, 1, 100, "%", "o-sl")
        + sSeg("Display type", "", "type", [["auto", "Automatic"], ["ssd1309", "SSD1309"], ["ssd1306", "SSD1306"], ["sh1106", "SH1106"]], c.type)
        + tg("rotate", "Upside down", "Turn the picture by 180°")
        + sBtn("Test the display", "", "o-test", "Test", "screen"))
      + sGrp("While music plays",
        sSeg("Look", "", "layout", [["classic", "Title + spectrum"], ["spectrum", "Big spectrum"], ["time", "Big time"]], c.layout)
        + sSeg("Animation", "", "anim", [["spectrum", "Spectrum"], ["vu", "VU meter"], ["none", "None"]], c.anim)
        + sSeg("In time with the sound", "If the bars move before the beat, pick a bigger number.", "delay", [["0", "0 s"], ["0.2", "0.2 s"], ["0.4", "0.4 s"], ["0.6", "0.6 s"], ["0.8", "0.8 s"]], String(c.delay))
        + sSeg("Time", "", "time", [["both", "Played / total"], ["elapsed", "Played"], ["remaining", "Remaining"], ["off", "Off"]], c.time)
        + tg("album", "Album name", "After the artist") + tg("quality", "Sound quality", "HI-RES · FLAC · AirPlay …")
        + sSeg("Scrolling of long titles", "", "scroll", [["slow", "Slow"], ["normal", "Normal"], ["fast", "Fast"]], c.scroll))
      + sGrp("Screensaver",
        tg("saver", "Screensaver", "Clock when no music plays, like the big screen")
        + sSeg("Look", "", "saver_style", [["clock_weather", "Clock + weather"], ["big_clock", "Big clock"], ["forecast", "Forecast"]], c.saver_style)
        + tg("saver_date", "Date", "Under the clock") + tg("saver_weather", "Weather", "Symbol and temperature")
        + tg("shift", "Move a little", "Against burn-in: shifts a few pixels now and then"))
      + sGrp("Night",
        sSeg("At night", "", "night", [["off", "Normal"], ["dim", "Dim"], ["dark", "Dark"]], c.night)
        + sSeg("Night from", "", "night_from", ["21:00", "22:00", "23:00", "00:00"].map((v) => [v, v]), c.night_from)
        + sSeg("Night until", "", "night_to", ["05:00", "06:00", "07:00", "08:00"].map((v) => [v, v]), c.night_to))
      + `<p class="note sx-n">Wiring: VCC → pin 1 (3.3 V), GND → pin 9, SDA → pin 3 (GPIO 2), SCL → pin 5 (GPIO 3). The display can share these pins with the DAC.</p>`);
    const save = async (patch) => {
      try {
        const r = await post("api/oled", patch); CFG.oled = r.oled; Object.assign(c, r.oled);
        if (r.restart && await confirmBox("The OLED display works after a restart. Restart now?", "Restart")) { await post("api/system/reboot"); toast("Restarting…"); }
      } catch (err) { toast(err.message); }
    };
    $$("[data-svc^=o_]", body).forEach((b) => b.onclick = () => {
      const k = b.dataset.svc.slice(2), on = !b.classList.contains("on");
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); save({ [k]: on });
    });
    bindSeg(body, async (k, v) => {
      await save({ [k]: k === "delay" ? +v : v });
      if (["layout", "anim", "time", "delay"].includes(k)) post("api/oled/demo", { kind: "play" }).catch(() => {});
      if (k === "saver_style") post("api/oled/demo", { kind: "saver" }).catch(() => {});
    });
    bindSliders($("#o-sl"), (k, v) => save({ brightness: v }));
    $("#o-test").onclick = async () => { const r = await post("api/oled/test").catch(() => ({})); toast(r.found ? "Look at the OLED: it shows OLED OK" : "No OLED found"); };
    clearInterval(window._ot); window._ot = setInterval(() => {
      if (sPage !== "oled" || !settingsOpen) return clearInterval(window._ot);
      const im = $("#o-img"); if (im) im.src = "api/oled/preview.png?t=" + Date.now();
    }, 500);
  } else if (sPage === "help") {
    // a problem → an email to the author with the version and hardware already in it; and the page to support the project.
    // The player's own screen has no browser: there a QR code for the support page (the email is only the address), everywhere else buttons.
    const h = await api("api/help?screen=" + (KIOSK ? innerWidth + "x" + innerHeight : "")); if (my !== sSeq) return;
    const card = (title, text, addr, url, qr, btn) => sWide(`<div class="hs"><div class="hx"><b>${esc(t(title))}</b><p>${esc(t(text))}${qr || /^http/.test(url) ? "" : " " + esc(INFO.version || "")}</p><span class="hm">${esc(addr)}</span>${KIOSK ? "" : `<a class="pill solid" href="${esc(url)}"${/^http/.test(url) ? ' target="_blank" rel="noopener"' : ""}>${esc(t(btn))}</a>`}</div>${KIOSK && qr ? `<div class="hq">${qr}</div>` : ""}</div>`);
    body.innerHTML = sPage1(sGrp("Problems and ideas", card("Something does not work, or do you have an idea?", "Write an email: what went wrong, or what you would like to see in the player or make better. Please add the version too:", h.address, h.mail, "", "Write an email"))
      + (h.support ? sGrp("Support", card("Do you like this player?", "It is free. If you want to, you can support the work on it with a small amount.", h.support.replace(/^https?:\/\/(www\.)?/, ""), h.support, h.support_qr, "Support the project")) : ""));
  } else if (sPage === "legal") {
    // short – only what has to be here (English, as published)
    const lic = [
      ["Raspberry Pi OS / Debian packages", "various open-source licences", "https://sources.debian.org"],
      ["Linux kernel", "GPL-2.0", "https://github.com/raspberrypi/linux"],
      ["MPD – Music Player Daemon", "GPL-2.0-or-later", "https://github.com/MusicPlayerDaemon/MPD"],
      ["Shairport Sync (AirPlay-compatible receiver)", "MIT (some parts other licences)", "https://github.com/mikebrady/shairport-sync"],
      ["NQPTP (timing for AirPlay 2)", "GPL-2.0", "https://github.com/mikebrady/nqptp"],
      ["upmpdcli (UPnP / OpenHome renderer)", "LGPL-2.1-or-later", "https://www.lesbonscomptes.com/upmpdcli/"],
      ["BlueZ / bluez-alsa (Bluetooth)", "GPL-2.0 / MIT", "https://github.com/bluez/bluez"],
      ["CamillaDSP (equalizer, downloaded when switched on)", "GPL-3.0", "https://github.com/HEnquist/camilladsp"],
      ["Chromium + cage (screen)", "BSD-3-Clause / MIT", "https://www.chromium.org"],
      ["Plymouth (boot screen)", "GPL-2.0-or-later", "https://gitlab.freedesktop.org/plymouth/plymouth"],
      ["Python, NumPy, Pillow", "PSF, BSD-3-Clause, MIT-CMU", "https://www.python.org"],
      ["Inter typeface", "SIL Open Font License 1.1", "https://rsms.me/inter/"]];
    const txt = (html) => sWide(`<div class="lg-t">${html}</div>`);
    const fold = (h, sub, v, html) => `<button class="sx-r sx-pk in" aria-expanded="false"><span class="sx-l"><b>${esc(t(h))}</b><small>${esc(t(sub))}</small></span><span class="sx-x"><span class="sx-v">${v}</span>${ic("chev", "chev")}</span></button>
        <div class="sx-more" hidden><div class="lg-t">${html}</div></div>`;
    body.innerHTML = sPage1(
      sGrp("Imprint", txt(`<b>One Audio Player</b> · Robert Mezei (DIYprojects3D) · <b>diyprojects3d@gmail.com</b><br>
        Free hobby software, for personal, non-commercial use only. Do not sell it or devices with it installed.
        No warranty – you use it at your own risk.`))
      + sGrp("Privacy", txt(`No account, no advertising, no tracking – nothing is sent to the author. Your settings and your music stay on this device.<br>
        For weather, covers, radio and updates the player asks these services, which see its IP address: Open-Meteo, OpenStreetMap, Deezer, iTunes, Last.fm, MusicBrainz, Cover Art Archive,
        radio-browser.info and the radio stations, GitHub, Debian and Raspberry Pi servers; Shazam only when song recognition is on.`))
      + sGrp("Trademarks", txt(`AirPlay, TIDAL, Qobuz, Bluetooth, Raspberry Pi and all other names, logos and covers belong to their owners, who do not
        endorse this project. The AirPlay receiver is independent and not certified by Apple.`))
      + sGrp("Sources and licences", fold("Sources", "Weather, towns, radio stations and covers", "", `Weather: Open-Meteo.com (CC BY 4.0)<br>Towns: © OpenStreetMap contributors<br>Radio: radio-browser.info<br>
        Covers: Deezer, iTunes, MusicBrainz, Cover Art Archive and Last.fm (<a href="https://www.last.fm" target="_blank" rel="noopener">last.fm</a>; not endorsed or certified by Last.fm)`)
      + fold("Licences", "Open-source software in this player", lic.length, `<table class="lic">${lic.map(([n, l, u]) => `<tr><td>${esc(n)}</td><td>${esc(l)}</td><td>${u ? esc(u) : ""}</td></tr>`).join("")}</table>
        Full licence texts on this device: <code>/usr/share/doc/&lt;package&gt;/copyright</code>. The source code of the GPL / LGPL parts can be requested
        at diyprojects3d@gmail.com for three years after each release.`))
      + `<p class="note sx-n">Version ${esc(INFO.version || "")}</p>`);
  } else if (sPage === "system") {
    body.innerHTML = sPage1(
      sGrp("", sVal("Version", "One Audio Player", INFO.version)
        + sRow("Device name", "Name shown in AirPlay and Bluetooth", `<div class="sx-two"><input class="s-input" id="n-in" value="${esc(CFG.device_name)}" maxlength="40" autocomplete="off" spellcheck="false" aria-label="${esc(t("Device name"))}"><button class="pill solid" id="n-save">${esc(t("Save"))}</button></div>`)
        + `<button class="sx-r in" data-page="lang"><span class="sx-l"><b>${esc(t("Language"))}</b></span><span class="sx-x"><span class="sx-v">${esc((I18N.known.find((x) => x[0] === I18N.lang) || [])[1] || "English")}</span>${ic("chev", "chev")}</span></button>`)
      + sGrp("Update",
        `<div id="u-net"></div>`)
      + sGrp("Raspberry Pi",
        `<div class="sx-r in" id="fan-card"><span class="sx-l"><b>${esc(t("Temperature"))}</b><small>…</small></span><div class="sx-x"><span class="sx-v">…</span></div></div>`
        + sRow("Cooling fan", "Quiet: from 60 °C · Automatic: from 50 °C · Cooler: from 45 °C", `<div class="seg" id="fan-modes">${[["quiet", "Quiet"], ["auto", "Automatic"], ["cool", "Cooler"], ["max", "Always full"]].map(([k, n]) => `<button data-v="${k}">${esc(t(n))}</button>`).join("")}</div>`)
        + `<div class="sx-r"><span class="sx-l"><b>${esc(t("USB power"))}</b><small id="usb-pw-n">${esc(t("Full: when a USB disk drops out. Only with a 5 V / 5 A supply."))}</small></span><div class="sx-x"><div class="seg" id="usb-pw"><button data-v="0">${esc(t("Normal (600 mA)"))}</button><button data-v="1">${esc(t("Full (1.6 A)"))}</button></div></div></div>`
        + sBtn("Run Wi-Fi setup again", "Like at the first start", "p-setup", "Start", "wifi")));
    $("#n-save").onclick = async () => { try { const r = await post("api/device/name", { name: $("#n-in").value }); CFG.device_name = $("#n-in").value = r.name; toast("Saved: " + r.name); } catch (e) { toast(e.message); } };
    $("#p-setup").onclick = () => { closeSettings(); setupForced = true; route(); };
    // updates from the project's page, by itself at night or with a tap
    const netShow = (u) => {
      const box = $("#u-net"); if (!box || !u || !u.online) return;
      const busy = !!u.state, sub = u.state === "loading" ? t("Loading…") : busy ? t("Installing… the player restarts in a minute.")
        : u.new ? (u.failed ? t("This version did not start here, the version before was put back.") : t("Your music and settings stay.")) : u.error === "offline" ? t("No connection to the update page.")
        : u.checked ? t("This is the newest version.") + " " + new Date(u.checked * 1000).toLocaleString(I18N.loc || "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : t("Not checked yet");
      box.innerHTML = `<div class="sx-r in"><span class="sx-l"><b>${esc(u.new ? t("New version") + " " + u.new : t("Online update"))}</b><small>${esc(sub)}</small></span><div class="sx-x"><button class="pill${u.new ? " solid" : ""}" id="u-chk"${busy ? " disabled" : ""}>${ic(u.new ? "update" : "refresh")}${esc(t(u.new ? "Install" : "Check now"))}</button></div></div>`
        + (u.new && u.notes ? `<div class="sx-w"><div class="lg-t u-notes">${esc(u.notes)}</div></div>` : "")
        + sTg("Automatic updates", "At night, when no music plays. Only versions signed by DIYprojects3D.", "autoupd", u.auto);
      $("#u-chk").onclick = async () => {
        $("#u-chk").disabled = true;
        if (!u.new) return netShow(await api("api/update?check=1").catch(() => u));
        netShow(Object.assign({}, u, { state: "loading" }));
        try { await post("api/update/online", {}); netShow(Object.assign({}, u, { state: "installing" })); toast(t("Installing… the player restarts in a minute.")); }
        catch (e) { toast(e.message); netShow(u); }
      };
      box.querySelector("[data-svc]").onclick = async (e) => { e.stopPropagation(); try { netShow(await post("api/update/auto", { on: !u.auto })); } catch (er) { toast(er.message); } };
    };
    api("api/update").then(netShow).catch(() => {});
    const fanShow = async () => {
      const f = await api("api/fan").catch(() => null); if (!f || sPage !== "system") return;
      $("#fan-card small").textContent = !f.present ? t("No fan found on the fan connector") : f.rpm != null ? (f.rpm > 0 ? t("Fan running") + " · " + f.rpm + " RPM" : t("Fan standing still (cool enough)")) : t("Fan connected");
      $("#fan-card .sx-v").textContent = f.temp != null ? f.temp.toFixed(1) + " °C" : "–";
      $$("#fan-modes button").forEach((b) => b.classList.toggle("on", b.dataset.v === (f.mode || "auto")));
      $$("#usb-pw button").forEach((b) => b.classList.toggle("on", b.dataset.v === (f.usb_full ? "1" : "0")));
      if (f.usb_full !== undefined && !!f.usb_full !== !!f.usb_full_now) $("#usb-pw-n").textContent = t("Saved. Restart the player to apply it.");
      fanT = setTimeout(fanShow, 3000);
    };
    clearTimeout(fanT); fanShow();
    $("#usb-pw").onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      $$("#usb-pw button").forEach((x) => x.classList.toggle("on", x === b));
      try { await post("api/usbpower", { on: b.dataset.v === "1" }); } catch (er) { return toast(er.message); }
      if (await confirmBox(t("Restart now so the new USB power setting takes effect?"), t("Restart"))) post("api/system/reboot").then(() => toast(t("Restarting…"))).catch(() => {});
      else toast(t("Saved. Restart the player to apply it."));
    };
    $("#fan-modes").onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      $$("#fan-modes button").forEach((x) => x.classList.toggle("on", x === b));
      try { await post("api/fan", { mode: b.dataset.v }); } catch (er) { return toast(er.message); }
      if (await confirmBox(t("Restart now so the new fan setting takes effect?"), t("Restart"))) post("api/system/reboot").then(() => toast(t("Restarting…"))).catch(() => {});
      else toast(t("Saved. Restart the player to apply it."));
    };
  }
  if (sPage !== "main" && sPage !== "extras" && sPage !== "system" && !isGPage(sPage)) return;   // the group icons open their pages too
  $$("[data-page]", body).forEach((b) => b.onclick = () => openSettings(b.dataset.page));
}
function bindSeg(root, cb) {
  $$("[data-tg]", root).forEach((b) => b.addEventListener("click", () => { const on = b.classList.toggle("on"); b.setAttribute("aria-pressed", on); cb(b.dataset.tg, on ? b.dataset.on : b.dataset.off); }));
  $$("[data-seg]", root).forEach((g) => g.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $$("button", g).forEach((x) => x.classList.toggle("on", x === b)); cb(g.dataset.seg, b.dataset.v);
  }));
}
/* power button on the home screen: restart or shut down */
function powerMenu() {
  const d = document.createElement("div");
  d.className = "cbox";
  d.innerHTML = `<div class="cbox-in pm" role="dialog" aria-modal="true"><p>${esc(t("Turn off the player?"))}</p>
    <div class="pm-b">${smallScr() && !S.standby ? "" : `<button class="pm-o" data-v="standby">${ic("standby")}<b>${esc(t(S.standby ? "Wake up" : "Standby"))}</b></button>`}<button class="pm-o" data-v="reboot">${ic("refresh")}<b>${esc(t("Restart"))}</b></button><button class="pm-o off" data-v="poweroff">${ic("power")}<b>${esc(t("Shut down"))}</b></button></div>
    <div class="cbox-b"><button class="pill" data-v="0">Cancel</button></div></div>`;
  const close = () => { d.classList.remove("on"); setTimeout(() => d.remove(), 200); };
  d.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-v]");
    if (!b) { if (e.target === d) close(); return; }
    close();
    if (b.dataset.v === "standby") post("api/standby", { on: !S.standby }).catch((er) => toast(er.message));
    if (b.dataset.v === "reboot") post("api/system/reboot").then(() => toast("Restarting…")).catch((er) => toast(er.message));
    if (b.dataset.v === "poweroff") post("api/system/poweroff").then(() => toast("Shutting down…")).catch((er) => toast(er.message));
  });
  document.body.appendChild(d);
  requestAnimationFrame(() => d.classList.add("on"));
}
$("#h-power").onclick = powerMenu;

/* themed yes/no box (instead of the browser's white "localhost says" dialog) */
/* "add to playlist": pick a list or type a new name */
async function plPicker(files) {
  let pl = [];
  try { pl = await api("api/playlists"); } catch (_) {}
  const d = document.createElement("div");
  d.className = "cbox";
  d.innerHTML = `<div class="cbox-in plp" role="dialog" aria-modal="true"><p>Add ${files.length > 1 ? files.length + " songs" : "the song"} to a playlist</p>
    <div class="plp-l">${pl.map((x) => `<button class="plp-o" data-n="${esc(x.name)}">${ic("list")}<b>${esc(x.name)}</b><small>${x.count}</small></button>`).join("")}</div>
    <div class="plp-new"><input class="s-input" id="plp-name" placeholder="New playlist name" maxlength="60" autocomplete="off"><button class="pill solid" id="plp-make">${ic("plus")}Create</button></div>
    <div class="cbox-b"><button class="pill" data-v="0">Cancel</button></div></div>`;
  const close = () => { oskHide(); d.classList.remove("on"); setTimeout(() => d.remove(), 200); };
  const addTo = async (name) => {
    try { const r = await post("api/playlist/add", { name, files }); toast(r.added ? `Added to “${r.name}”` : `Already in “${r.name}”`); close(); if (tab === "lists" && !view) renderList(true); }
    catch (err) { toast(err.message); }
  };
  d.addEventListener("click", (e) => {
    const o = e.target.closest("[data-n]"); if (o) return addTo(o.dataset.n);
    if (e.target.closest("#plp-make")) { const n = $("#plp-name", d).value.trim(); if (!n) return $("#plp-name", d).focus(); return addTo(n); }
    if (e.target.closest("[data-v]") || e.target === d) close();
  });
  document.body.appendChild(d);
  requestAnimationFrame(() => d.classList.add("on"));
  if (!pl.length) setTimeout(() => $("#plp-name", d).focus(), 250);
}
/* a small menu: title, a line under it and big buttons; resolves with the chosen key (or null) */
function menuBox(title, sub, items) {
  return new Promise((done) => {
    const d = document.createElement("div");
    d.className = "cbox";
    d.innerHTML = `<div class="cbox-in mbox" role="dialog" aria-modal="true"><p>${esc(title)}</p>${sub ? `<small>${esc(sub)}</small>` : ""}
      <div class="mbox-l">${items.map(([k, label, icon, danger]) => `<button class="pill ${danger ? "danger" : ""}" data-k="${k}">${ic(icon)}${esc(label)}</button>`).join("")}</div>
      <div class="cbox-b"><button class="pill" data-k="">Cancel</button></div></div>`;
    const close = (v) => { d.classList.remove("on"); setTimeout(() => d.remove(), 200); done(v || null); };
    d.addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) close(b.dataset.k); else if (e.target === d) close(null); });
    document.body.appendChild(d);
    requestAnimationFrame(() => d.classList.add("on"));
  });
}

/* pick a cover from the internet by hand (the automatic one is missing or wrong) */
async function coverPicker(a) {
  const d = document.createElement("div");
  d.className = "cbox";
  d.innerHTML = `<div class="cbox-in cpick" role="dialog" aria-modal="true"><p>Cover for “${esc(a.album)}”</p><small>${esc(a.artist)}</small>
    <div class="cp-q"><input class="s-input" id="cp-q" placeholder="Search: artist and album" autocomplete="off" value="${esc([a.artist === "Various Artists" ? "" : a.artist, a.album].filter(Boolean).join(" "))}"><button class="pill solid" id="cp-go">${ic("search")}Search</button></div>
    <div class="cp-grid"><p class="note">Searching…</p></div>
    <div class="cbox-b"><button class="pill" data-k="reset">${ic("refresh")}Automatic cover</button><button class="pill" data-k="">Close</button></div></div>`;
  const close = () => { d.classList.remove("on"); setTimeout(() => d.remove(), 200); };
  const done = (v) => { ALBUMS = null; close(); setTimeout(() => renderList(true), 300); toast(v ? "Cover changed" : "Automatic cover again"); };
  d.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-url]");
    if (c) {
      c.classList.add("busy");
      try { await post("api/cover/set", { album: a.album, artist: a.artist, url: c.dataset.url }); done(true); } catch (err) { toast(err.message); c.classList.remove("busy"); }
      return;
    }
    if (e.target.closest("#cp-go")) { oskHide(); $("#cp-q", d).blur(); return search($("#cp-q", d).value.trim()); }
    const b = e.target.closest("[data-k]");
    if (b && b.dataset.k === "reset") { await post("api/cover/reset", { album: a.album, artist: a.artist }).catch(() => {}); return done(false); }
    if (b || e.target === d) close();
  });
  document.body.appendChild(d);
  requestAnimationFrame(() => d.classList.add("on"));
  const g = $(".cp-grid", d);
  $("#cp-q", d).addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#cp-go", d).click(); } });
  // only the newest search may write its answer (a slow, empty first one used to overwrite the second)
  let no = 0, busyQ = null;
  async function search(q) {
    if (busyQ === q) return;                       // the same words are being looked up already
    busyQ = q; const my = ++no;
    g.innerHTML = `<p class="note">${esc(t("Searching…"))}</p>`;
    try {
      const r = await api("api/cover/search?" + new URLSearchParams({ album: a.album, artist: a.artist, q: q || "" }));
      if (my !== no) return;
      g.innerHTML = r.length ? r.map((x) => `<button class="cp" data-url="${esc(x.url)}"><img src="${esc(x.thumb)}" alt="" loading="lazy"><span>${esc(x.title)}</span><small>${esc(x.artist)} · ${esc(x.src)}</small></button>`).join("")
        : `<p class="note">${esc(t("Nothing found. Try other words, e.g. only the artist, or only the album."))}</p>`;
    } catch (e) {
      if (my !== no) return;
      g.innerHTML = `<p class="note">${esc(t(e.message === "busy" ? "The cover service is busy right now. Please try again in a minute." : "No internet connection?"))}</p>`;
    }
    if (my === no) busyQ = null;
  }
  search("");
}

/* hold a finger on an album: play, shuffle, add to a list, delete it from the USB stick */
async function albumMenu(a) {
  const items = [["play", "Play", "play"], ["shuffle", "Shuffle", "shuffle"], ["list", "Add to a list", "plus"], ["cover", "Change the cover", "search"]];
  if (a.del) items.push(["del", "Delete from the USB stick", "trash", true]);
  const k = await menuBox(a.album, [a.artist, a.year].filter(Boolean).join(" · "), items);
  try {
    if (k === "play" || k === "shuffle") {
      await playAlbum(a, 0);
      if ((k === "shuffle") !== !!S.random) await post("api/cmd", { cmd: "random" });
      homeForced = false; route();
    } else if (k === "list") {
      const tr = await api("api/album?" + new URLSearchParams({ album: a.album, artist: a.artist, dir: a.dir || "" }));
      plPicker(tr.map((t) => t.file));
    } else if (k === "cover") {
      coverPicker(a);
    } else if (k === "del") {
      if (!await confirmBox(`Delete “${a.album}” (${a.artist}) from the USB stick? The songs are removed from the stick for good.`, "Delete", true)) return;
      toast("Deleting…");
      const r = await post("api/album/delete", { album: a.album, artist: a.artist, dir: a.dir || "" });
      toast(`Deleted · ${r.deleted} songs`);
      ALBUMS = null; if (view && view.type === "album" && view.a.album === a.album) view = view.parent;
      setTimeout(() => renderList(true), 600);
    }
  } catch (err) { toast(err.message); }
}
(() => {
  let tm = null, sx = 0, sy = 0;
  const L = $("#list");
  const cancel = () => { clearTimeout(tm); tm = null; };
  L.addEventListener("pointerdown", (e) => {
    const li = e.target.closest("li[data-album]"); if (!li) return;
    sx = e.clientX; sy = e.clientY; cancel();
    tm = setTimeout(() => { tm = null; swallowClick = Date.now() + 700; li.classList.add("held"); setTimeout(() => li.classList.remove("held"), 300);
      if (navigator.vibrate) navigator.vibrate(15); albumMenu(ALBUMS[+li.dataset.album]); }, 600);
  });
  L.addEventListener("pointermove", (e) => { if (tm && Math.hypot(e.clientX - sx, e.clientY - sy) > 10) cancel(); });
  ["pointerup", "pointercancel", "pointerleave"].forEach((ev) => L.addEventListener(ev, cancel));
  L.addEventListener("contextmenu", (e) => { if (e.target.closest("li[data-album]")) e.preventDefault(); });
})();

function confirmBox(msg, okText = "OK", danger = false) {
  return new Promise((done) => {
    const d = document.createElement("div");
    d.className = "cbox";
    d.innerHTML = `<div class="cbox-in" role="dialog" aria-modal="true"><p>${esc(msg)}</p>
      <div class="cbox-b"><button class="pill" data-v="0">Cancel</button><button class="pill solid ${danger ? "danger" : ""}" data-v="1">${esc(okText)}</button></div></div>`;
    const close = (v) => { d.classList.remove("on"); setTimeout(() => d.remove(), 200); done(v); };
    d.addEventListener("click", (e) => { const b = e.target.closest("[data-v]"); if (b) close(b.dataset.v === "1"); else if (e.target === d) close(false); });
    document.body.appendChild(d);
    requestAnimationFrame(() => d.classList.add("on"));
  });
}

/* ============================================================ first start: Wi-Fi */
let wifiNets = [], pickSsid = null;
const bars = (sig) => `<span class="bars">${[0, 1, 2, 3].map((i) => `<i class="${sig > i * 25 + 5 ? "on" : ""}" style="height:${30 + i * 23}%"></i>`).join("")}</span>`;
const wifiRows = (nets) => nets.map((n, i) => `<button data-i="${i}" class="${n.active ? "on" : ""}"><span class="n">${esc(n.ssid)}${n.known ? ` <small class="wk">${esc(t("saved"))}</small>` : ""}</span>${n.secure ? `<span class="lk">${ic("lock")}</span>` : ""}${bars(n.signal)}</button>`).join("")
  || '<p class="note" style="padding:16px">No networks found. Tap Scan.</p>';
function bindWifiRows(root, nets, fromSettings) {
  $$("button[data-i]", root).forEach((b) => b.onclick = () => {
    const n = nets[+b.dataset.i];
    if (fromSettings) { settingsOpen = false; setupForced = true; route(); }
    if (n.known && n.secure && !n.active) return connectSaved(n.ssid);   // joined before – no password needed
    askPassword(n.ssid, n.secure);
  });
}
async function connectSaved(ssid) {
  pickSsid = ssid;
  setupShow("busy"); $("#busy-msg").textContent = t("Connecting to") + " " + ssid + "…";
  try {
    const r = await post("api/wifi/connect", { ssid, password: "" });
    if (!r.ok) throw Object.assign(new Error(r.error), { saved: r.saved_failed });
    $("#done-msg").textContent = ssid + (r.ip ? " · " + r.ip : "") + " · open http://" + (r.ip || "") + " on your phone to control the player";
    setupShow("done");
  } catch (e) {
    askPassword(ssid, true);
    $("#pass-msg").textContent = e.saved ? t("The saved password did not work – type it again.") : (e.message || "Could not connect.");
  }
}
async function chooseLang(c) {
  CFG.language = c;
  await I18N.set(c);
  post("api/config", { language: c }).catch(() => {});
}
let wz = false;      // wz: the first-start wizard is running
const WZ_DOT = { lang: 0, welcome: 1, list: 2, pass: 2, phone: 2, busy: 2, done: 2, name: 3, dac: 4, where: 5, ready: 6 };
const dacUnset = (c) => !c || !c.type || c.type === "auto" || (c.type === "hat" && (!c.dac || c.dac === "auto"));
let wzRestart = false;                 // the chosen sound card needs one restart, at the end of the first start
function setupShow(step) {
  $$(".setup-step").forEach((s) => (s.hidden = s.dataset.step !== step));
  document.documentElement.classList.toggle("WZ", wz);
  const dots = $("#wz-dots"); dots.hidden = !wz || step === "phone" || step === "busy";
  [...dots.children].forEach((d, i) => d.classList.toggle("on", i === WZ_DOT[step]));
  if (step === "done") $("#done-go").textContent = wz ? "Continue" : "Start listening";
  if (step === "lang") { $("#wz-langs").innerHTML = I18N.known.map(([c, n]) => `<button class="pill lang-pill${c === I18N.lang ? " on" : ""}" data-lang="${c}">${n}</button>`).join("");
    $$("#wz-langs [data-lang]").forEach((b) => (b.onclick = async () => { await chooseLang(b.dataset.lang); setupShow("lang"); })); }
  if (step === "name") { $("#wz-name").value = CFG.device_name || ""; $("#wz-name-msg").textContent = ""; }
  if (step === "dac") wzDacs();
  if (step === "where") $("#wz-where-msg").textContent = "";
  if (step === "ready") {
    const ip = INFO.wifi && INFO.wifi.ip;
    $("#wz-sum").textContent = (CFG.device_name || "Your player") + " is ready" + (ip ? ". Control it from your phone at http://" + ip : ".");
    $("#wz-re").hidden = !wzRestart; $("#wz-finish").textContent = t(wzRestart ? "Restart" : "Start listening");
  }
  if (step === "list") loadNets();
  if (step === "phone") {
    api("api/wifi/hotspot").then((h) => { $("#hs-ssid").textContent = h.ssid; $("#hs-pass").textContent = h.password; });
    fetch("api/wifi/qr").then((r) => (r.ok ? r.text() : "")).then((svg) => ($("#qr").innerHTML = svg || '<p class="note" style="color:#111;padding:20px">QR code not available</p>'));
  }
  if (step !== "pass") oskHide();
}
async function loadNets(rescan = true) {
  $("#wifi-list").innerHTML = '<p class="note" style="padding:16px">Searching for networks…</p>';
  wifiNets = await api("api/wifi/scan?rescan=" + (rescan ? 1 : 0)).catch(() => []);
  $("#wifi-list").innerHTML = wifiRows(wifiNets);
  bindWifiRows($("#wifi-list"), wifiNets, false);
}
function askPassword(ssid, secure) {
  pickSsid = ssid;
  setupShow("pass");
  $("#pass-ssid").textContent = ssid || "";
  $("#pass-ssid").hidden = !ssid; $("#ssid-field").hidden = !!ssid;
  $("#pass-in").value = ""; $("#pass-in").type = "password"; $("#pass-eye").classList.remove("on"); $("#pass-msg").textContent = "";
  $("#pass-in").hidden = secure === false; $("#pass-eye").hidden = secure === false;
  if (secure === false) return connectWifi();
  setTimeout(() => (ssid ? $("#pass-in") : $("#ssid-in")).focus(), 50);
}
async function connectWifi() {
  const ssid = pickSsid || $("#ssid-in").value.trim();
  if (!ssid) return ($("#pass-msg").textContent = "Type the network name.");
  setupShow("busy"); $("#busy-msg").textContent = "Connecting to " + ssid + "…";
  try {
    const r = await post("api/wifi/connect", { ssid, password: $("#pass-in").value });
    if (!r.ok) throw new Error(r.error);
    $("#done-msg").textContent = ssid + (r.ip ? " · " + r.ip : "") + " · open http://" + (r.ip || "") + " on your phone to control the player";
    setupShow("done");
  } catch (e) {
    setupShow("pass"); $("#pass-msg").textContent = e.message || "Could not connect.";
  }
}
$("#wifi-rescan").onclick = () => loadNets(true);
$("#wifi-other").onclick = () => askPassword(null, true);
$("#pass-back").onclick = () => setupShow("list");
$("#pass-go").onclick = connectWifi;
$("#pass-eye").onclick = (e) => {   // see what was typed – most failed joins are a mistyped password
  e.preventDefault(); const i = $("#pass-in"), show = i.type === "password";
  i.type = show ? "text" : "password"; $("#pass-eye").classList.toggle("on", show); i.focus();
};
$("#pass-in").addEventListener("keydown", (e) => e.key === "Enter" && connectWifi());
$("#to-phone").onclick = () => setupShow("phone");
$("#phone-back").onclick = () => setupShow("list");
$("#wz-lang-next").onclick = () => setupShow("welcome");
$("#wz-start").onclick = () => setupShow(INFO.wifi && INFO.wifi.connected ? "name" : "list");
$("#wifi-back").onclick = () => setupShow("welcome");
$("#wz-welcome-back").onclick = () => setupShow("lang");
$("#wifi-skip").onclick = () => setupShow("name");
$("#wz-name-back").onclick = () => setupShow(INFO.wifi && INFO.wifi.connected ? "welcome" : "list");
$("#wz-name-next").onclick = async () => {
  const n = $("#wz-name").value.trim();
  if (!n) return ($("#wz-name-msg").textContent = "Type a name.");
  if (n !== CFG.device_name) { try { const r = await post("api/device/name", { name: n }); CFG.device_name = r.name; document.title = r.name; } catch (e) { return ($("#wz-name-msg").textContent = e.message || "Could not save the name."); } }
  oskHide(); setupShow("dac");
};
$("#wz-name").addEventListener("keydown", (e) => e.key === "Enter" && $("#wz-name-next").click());
const wzPick = cityPicker($("#wz-city"), $("#wz-sug"));
$("#wz-where-back").onclick = () => { oskHide(); setupShow("dac"); };
/* first start: which sound card? Always chosen by hand */
let wzDac = null;
async function wzDacs() {
  const msg = $("#wz-dac-msg"), box = $("#wz-dacs"); msg.textContent = "";
  const a = await api("api/audio").catch(() => null);
  if (!a) { msg.textContent = "Could not load the list."; return; }
  if (!wzDac && !dacUnset(a.config)) wzDac = a.config.type === "hat" ? a.config.dac : a.config.type;
  const rows = [["usb", "USB DAC", "Plugged into a USB port"], ["hdmi", "HDMI", "Sound through the screen or TV"], ...a.dacs.map((d) => [d.id, d.name, d.note])];
  box.innerHTML = rows.map(([id, n, x]) => `<button data-d="${esc(id)}" class="${id === wzDac ? "on" : ""}"><span class="o"></span><span class="t">${esc(t(n))}</span><span class="x">${esc(t(x))}</span></button>`).join("");
  $$("[data-d]", box).forEach((b) => (b.onclick = () => { wzDac = b.dataset.d; msg.textContent = ""; $$("[data-d]", box).forEach((x) => x.classList.toggle("on", x === b)); }));
}
$("#wz-dac-back").onclick = () => setupShow("name");
$("#wz-dac-skip").onclick = () => setupShow("where");
$("#wz-dac-next").onclick = async () => {
  const msg = $("#wz-dac-msg");
  if (!wzDac) return (msg.textContent = "Choose your sound card, or skip it for now.");
  msg.textContent = "Saving…";
  try { const r = await post("api/audio", wzDac === "usb" || wzDac === "hdmi" ? { type: wzDac } : { type: "hat", dac: wzDac }); wzRestart = wzRestart || !!r.restart; }
  catch (e) { return (msg.textContent = e.message || "Could not save."); }
  setupShow("where");
};
$("#wz-where-next").onclick = async () => {
  const msg = $("#wz-where-msg"), city = $("#wz-city").value.trim();
  msg.textContent = "Saving…";
  try {
    CFG.weather = Object.assign({}, CFG.weather, { enabled: true, city, latitude: city && wzPick.picked ? wzPick.picked.lat : null, longitude: city && wzPick.picked ? wzPick.picked.lon : null });
    await post("api/config", { weather: CFG.weather }); wLoaded = 0;
    if (city) { const w = await api("api/weather").catch(() => null); if (!w || !w.current) { msg.textContent = "Couldn’t find that place. Check the spelling."; return; } }
  } catch (e) { return (msg.textContent = e.message || "Could not save."); }
  oskHide(); setupShow("ready");
};
$("#wz-city").addEventListener("keydown", (e) => e.key === "Enter" && $("#wz-where-next").click());
$("#setup-close").onclick = async () => { setupForced = false; CFG.setup_done = true; homeForced = true; screen = null; await post("api/setup/done").catch(() => {}); route(); };
$("#wz-finish").onclick = async () => { CFG.setup_done = CFG.wizard_done = true; await post("api/setup/done").catch(() => {});
  if (wzRestart) { wzRestart = false; $("#wz-finish").disabled = true; $("#wz-re").textContent = "Restarting…"; try { await post("api/system/reboot"); setTimeout(() => location.reload(), 45000); return; } catch (_) { $("#wz-finish").disabled = false; } }
  wz = false; setupForced = false; INFO = await api("api/info").catch(() => INFO); homeForced = true; screen = null; route(); };
$("#done-go").onclick = async () => {
  if (wz) return setupShow("name"); setupForced = false; CFG.setup_done = true; await post("api/setup/done").catch(() => {}); INFO = await api("api/info").catch(() => INFO); screen = null; route(); };


/* Town picker: type, get suggestions from Open-Meteo, tap one. Used in Settings and in the first-start wizard. */
function cityPicker(input, list, onPick) {
  let tm = 0, seq = 0;
  const st = { picked: null };
  const clear = () => { list.innerHTML = ""; list.hidden = true; };
  input.addEventListener("input", () => {
    st.picked = null; clearTimeout(tm);
    const q = input.value.trim();
    if (q.length < 2) return clear();
    list.innerHTML = `<div class="sug-note">${esc(t("Searching…"))}</div>`; list.hidden = false;
    tm = setTimeout(async () => {
      const my = ++seq;
      const r = await api("api/geocode?q=" + encodeURIComponent(q) + "&lang=" + encodeURIComponent(CFG.language || "en")).catch(() => null);
      if (my !== seq) return;
      if (!r) return clear();
      if (r.error) { list.innerHTML = `<div class="sug-note">${esc(t("No internet connection to look up towns."))}</div>`; list.hidden = false; return; }
      if (!r.results.length) { list.innerHTML = `<div class="sug-note">${esc(t("No town found. Check the spelling."))}</div>`; list.hidden = false; return; }
      list.innerHTML = r.results.map((x, i) => `<button type="button" class="sug-i" data-i="${i}"><b>${esc(x.name)}</b><span>${esc(x.region)}</span></button>`).join("");
      list.hidden = false; list._res = r.results;
    }, 280);
  });
  list.addEventListener("click", (e) => {
    const b = e.target.closest(".sug-i"); if (!b) return;
    const x = list._res[+b.dataset.i]; st.picked = x; input.value = x.name; clear(); oskHide(); input.blur(); onPick && onPick(x);
  });
  return st;
}

/* ============================================================ on-screen keyboard (device screen only) */
let oskTarget = null, oskShift = false, oskCaps = false, oskSym = false, oskShiftT = 0;
const OSK_ROWS = { abc: ["1234567890", "qwertzuiop", "asdfghjkl", "yxcvbnm"], sym: ["1234567890", "@#$%&*-+()", "!?\"':;/_=", ".,~<>[]{}"] };
function oskRender() {
  const rows = OSK_ROWS[oskSym ? "sym" : "abc"], up = oskShift || oskCaps;
  const key = (k) => `<button tabindex="-1" data-k="${esc(k)}">${esc(up ? k.toUpperCase() : k)}</button>`;
  $("#osk").innerHTML = `<div class="osk-pv"><span class="osk-lab" id="osk-lab"></span><span class="osk-txt"><span id="osk-txt"></span><i class="osk-caret"></i></span><button tabindex="-1" class="osk-clr" data-k="clr" aria-label="${esc(t("Delete everything"))}">${ic("close")}</button></div>` + rows.map((r, i) => `<div class="r">${i === 3 ? `<button tabindex="-1" class="w ${oskCaps ? "lock" : oskShift ? "on" : ""}" data-k="shift" aria-label="Capital letters">${oskCaps ? "⇪" : "⇧"}</button>` : ""}${[...r].map(key).join("")}${i === 3 ? `<button tabindex="-1" class="w" data-k="del" aria-label="Delete">${ic("del")}</button>` : ""}</div>`).join("")
    + `<div class="r"><button tabindex="-1" class="w" data-k="sym">${oskSym ? "abc" : "?123"}</button><button tabindex="-1" class="sp" data-k=" " aria-label="Space"></button><button tabindex="-1" class="w ok" data-k="ok">Done</button></div>`;
}
// what you type is shown on top of the keyboard – the field itself can be hidden behind it
function oskPv() {
  const t = oskTarget, tx = $("#osk-txt"); if (!t || !tx) return;
  const lab = (t.closest("label") && $(".cap", t.closest("label")) ? $(".cap", t.closest("label")).textContent : "") || t.getAttribute("aria-label") || t.placeholder || "";
  $("#osk-lab").textContent = lab;
  // passwords: dots, only the last letter typed shows for a moment (like on a phone)
  if (t.type === "password" || t.dataset.pw) {
    const v = t.value, fresh = Date.now() - (window._oskLast || 0) < 1100;
    tx.textContent = v ? "•".repeat(v.length - (fresh ? 1 : 0)) + (fresh ? v.slice(-1) : "") : "";
    clearTimeout(window._oskPwT); if (fresh) window._oskPwT = setTimeout(oskPv, 1150);
  } else tx.textContent = t.value;
  tx.parentNode.scrollLeft = 1e6;
  const c = $("#osk .osk-clr"); if (c) c.style.visibility = t.value ? "" : "hidden";
}
// the keyboard closes by itself after 45 s without a key press
let oskIdle;
function oskKeepAlive() { clearTimeout(oskIdle); oskIdle = setTimeout(() => { const t = oskTarget; oskHide(); if (t) t.blur(); }, 45000); }
function oskShow(el) { if (!KIOSK) return; if (oskTarget !== el) { oskShift = false; oskCaps = false; oskSym = false; } oskTarget = el; oskRender(); oskPv(); $("#osk").hidden = false; document.documentElement.classList.add("osk-open"); oskKeepAlive(); if (el.closest("#s-body")) setTimeout(() => el.scrollIntoView({ block: "center" }), 60); }
// the writing mark is always at the end, as the line above the keys shows it – a tap on the beginning of the text had put it
// there, and "delete" had nothing to delete
function oskEnd(t) { if (KIOSK && t && t === oskTarget) try { t.setSelectionRange(t.value.length, t.value.length); } catch (_) {} }
document.addEventListener("click", (e) => { if (e.target === oskTarget) oskEnd(e.target); });
function oskHide() { clearTimeout(oskIdle); $("#osk").hidden = true; oskTarget = null; document.documentElement.classList.remove("osk-open"); }
document.addEventListener("focusin", (e) => { if (e.target.matches("input:not([type=range]):not([type=file]):not([type=color])")) oskShow(e.target); });
// a tap anywhere outside the keyboard (and outside the text field) puts it away – it could get stuck open
document.addEventListener("pointerdown", (e) => {
  if ($("#osk").hidden || e.target.closest("#osk")) return;
  if (oskTarget && (e.target === oskTarget || e.target.matches("input:not([type=range]):not([type=file]):not([type=color]), textarea"))) return;
  // … but only when the finger is up again: hiding it moves the page, and the button under the finger
  // slipped away before the tap counted (the search button in the cover window had to be pressed again and again)
  const t = oskTarget;
  const up = () => {
    removeEventListener("pointerup", up, true); removeEventListener("pointercancel", up, true);
    setTimeout(() => { if (oskTarget !== t) return; oskHide(); if (t) t.blur(); }, 30);
  };
  addEventListener("pointerup", up, true); addEventListener("pointercancel", up, true);
}, true);
// keep the text field focused while keys are touched (touch screens may otherwise move the focus to the key)
["pointerdown", "mousedown"].forEach((ev) => $("#osk").addEventListener(ev, (e) => e.preventDefault()));
function oskPress(b) {
  const t = oskTarget; if (!b || !t || !document.body.contains(t)) return;
  oskKeepAlive();
  const k = b.dataset.k;
  if (k === "shift") {
    const now = Date.now();
    if (oskCaps) { oskCaps = false; oskShift = false; }
    else if (oskShift && now - oskShiftT < 450) { oskCaps = true; oskShift = false; }   // double tap: caps lock
    else oskShift = !oskShift;
    oskShiftT = now; return oskRender();
  }
  if (k === "sym") { oskSym = !oskSym; return oskRender(); }
  if (k === "show") { if (t.type === "password") { t.type = "text"; t.dataset.pw = "1"; } else if (t.dataset.pw === "1") t.type = "password"; b.textContent = t.type === "password" ? "Show" : "Hide"; return; }
  if (k === "ok") { if (t.id === "wz-name") { oskHide(); t.blur(); $("#wz-name-next").click(); return; } if (t.id === "wz-city") { oskHide(); t.blur(); $("#wz-where-next").click(); return; } if (t.id === "w-in") { oskHide(); t.blur(); $("#w-save").click(); return; } if (t.id === "n-in") { oskHide(); t.blur(); $("#n-save").click(); return; }
    if (t.id === "pass-in" || t.id === "ssid-in") connectWifi(); if (t.id === "plp-name") { oskHide(); t.blur(); const m = $("#plp-make"); if (m) m.click(); return; }
    if (t.id === "cp-q") { oskHide(); t.blur(); const m = $("#cp-go"); if (m) m.click(); return; } oskHide(); t.blur(); return; }
  let s = t.selectionStart, en = t.selectionEnd;
  if (s == null || en == null || s === en) { s = en = t.value.length; }
  if (k === "clr") { t.value = ""; }
  else if (k === "del") { const a = s === en ? Math.max(0, s - 1) : s; t.value = t.value.slice(0, a) + t.value.slice(en); try { t.setSelectionRange(a, a); } catch (_) {} }
  else {
    const ch = oskShift || oskCaps ? k.toUpperCase() : k;
    t.value = t.value.slice(0, s) + ch + t.value.slice(en);
    try { t.setSelectionRange(s + 1, s + 1); } catch (_) {}
    if (oskShift) { oskShift = false; oskRender(); }   // one capital, then back to small letters
  }
  if (document.activeElement !== t) t.focus({ preventScroll: true });
  t.dispatchEvent(new Event("input", { bubbles: true }));
}
// act on the finished tap (works the same for touch, mouse and pen)
$("#osk").addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); const b = e.target.closest("button");
  window._oskLast = b && b.dataset.k && b.dataset.k.length === 1 ? Date.now() : 0; oskPress(b); oskPv(); });
document.addEventListener("input", (e) => { if (e.target === oskTarget) oskPv(); });
// hold "delete" and it goes on deleting
(() => {
  let tm = null;
  const stop = () => { clearInterval(tm); clearTimeout(tm); tm = null; };
  $("#osk").addEventListener("pointerdown", (e) => {
    const b = e.target.closest('[data-k="del"]'); stop(); if (!b) return;
    tm = setTimeout(() => { tm = setInterval(() => { if (!oskTarget || !oskTarget.value) return stop(); oskPress($('#osk [data-k="del"]')); oskPv(); }, 70); }, 450);
  });
  ["pointerup", "pointercancel"].forEach((n) => addEventListener(n, stop, true));
})();

/* ============================================================ clock & weather screen (device screen only) */
let lastPlaying = Date.now(), lastTouch = Date.now(), saverOn = false, wLoaded = 0;
function clocks() {
  const d = new Date();
  let h = d.getHours();
  const h24 = CFG.clock.clock_24h !== false;
  if (!h24) h = h % 12 || 12;
  const hs = h24 ? String(h).padStart(2, "0") : String(h), ms = String(d.getMinutes()).padStart(2, "0");
  const dTxt = d.toLocaleDateString(I18N.loc, { weekday: "long", day: "numeric", month: "long" });
  const goldDate = CFG.clock.style === "gold";
  const dHtml = goldDate ? `<span class="g-wd">${esc(d.toLocaleDateString(I18N.loc, { weekday: "long" }))}</span><span class="g-dm">${esc(d.toLocaleDateString(I18N.loc, { day: "numeric", month: "long" }))}</span>` : null;
  if ($("#c-date").dataset.v !== (dHtml || dTxt)) { if (dHtml) $("#c-date").innerHTML = dHtml; else $("#c-date").textContent = dTxt; $("#c-date").dataset.v = dHtml || dTxt; }
  const st = ["minimal", "analog", "gold"].includes(CFG.clock.style) ? CFG.clock.style : "classic";
  const ct = $("#c-time");
  if (st === "gold") {
    if (ct.dataset.v !== "g" + hs + ms) { ct.innerHTML = `<span class="g-h">${hs}</span><span class="g-m">${ms}</span>`; ct.dataset.v = "g" + hs + ms; }
  } else { if (ct.textContent !== `${hs}:${ms}`) ct.textContent = `${hs}:${ms}`; ct.dataset.v = ""; }   // only when it changes: it was drawn anew every second
  // Gold: the date sits at the top of the weather column
  const cd = $("#c-date"), gr = st === "gold" && !$("#c-right").hidden, want = gr ? $("#c-right") : $("#c-time").parentNode;   // no weather: the date stays under the time
  if (cd.parentNode !== want) { if (gr) want.prepend(cd); else $("#c-time").after(cd); }
  const sv = $("#saver");
  if (sv.dataset.style !== st) { sv.dataset.style = st; sv.className = sv.className.replace(/\bCS-\S+/g, "").trim() + " CS-" + st; }
  if (st === "analog") {
    const tk = $("#a-ticks");
    if (!tk.childNodes.length) tk.innerHTML = Array.from({ length: 60 }, (_, i) => { const a = i * 6 * Math.PI / 180, big = i % 5 === 0, r1 = big ? 80 : 86, r2 = 90;
      return `<line class="${big ? "tb" : "ts"}" x1="${100 + r1 * Math.sin(a)}" y1="${100 - r1 * Math.cos(a)}" x2="${100 + r2 * Math.sin(a)}" y2="${100 - r2 * Math.cos(a)}"/>`; }).join("");
    const s = d.getSeconds(), m = d.getMinutes() + s / 60, hh = (d.getHours() % 12) + m / 60;
    $("#a-h").setAttribute("transform", `rotate(${hh * 30} 100 100)`);
    $("#a-m").setAttribute("transform", `rotate(${m * 6} 100 100)`);
    $("#a-s").setAttribute("transform", `rotate(${s * 6} 100 100)`);
  }
}
async function loadWeather() {
  if (CFG.weather.enabled === false) { $("#c-right").hidden = true; $("#c-line").innerHTML = ""; return; }
  if (Date.now() - wLoaded < 10 * 60 * 1000) return;
  try {
    const w = await api("api/weather");
    if (!w || !w.current) throw 0;
    wLoaded = Date.now();
    const c = w.current, [icn, desc] = wInfo(c.weather_code, c.is_day !== 0), d = w.daily;
    const DN0 = [0, 1, 2, 3, 4, 5, 6].map((i) => { const x = new Date(2024, 0, 7 + i).toLocaleDateString(I18N.loc, { weekday: "short" }).replace(/\.$/, ""); return x.charAt(0).toUpperCase() + x.slice(1); });
    const hm = (v) => (v || "").slice(11, 16);
    const lat = w.latitude, wIco = (icn === "moon" || icn === "partlyNight") ? moonSvg(icn === "partlyNight", lat) : W_SVG[icn];
    wNow = { icn, ico: wIco, desc, day: c.is_day !== 0, sr: hm(d.sunrise && d.sunrise[0]), ss: hm(d.sunset && d.sunset[0]), t: Math.round(c.temperature_2m), city: w.city || "", hi: Math.round(d.temperature_2m_max[0]), lo: Math.round(d.temperature_2m_min[0]),
      fc: d.time.slice(1, 5).map((t, i) => ({ d: DN0[new Date(t + "T12:00").getDay()], icn: wInfo(d.weather_code[i + 1])[0], hi: Math.round(d.temperature_2m_max[i + 1]), lo: Math.round(d.temperature_2m_min[i + 1]) })) };
    $("#c-icon").innerHTML = wIco;
    $("#c-temp").textContent = Math.round(c.temperature_2m) + "°";
    $("#c-desc").textContent = desc;
    $("#c-meta").innerHTML = (w.city ? `<span class="c-city">${esc(w.city)}</span><br>` : "") + `<span class="c-more">Feels like ${Math.round(c.apparent_temperature)}° · Wind ${Math.round(c.wind_speed_10m)} km/h<br>` +
      `Today ${Math.round(d.temperature_2m_max[0])}° / ${Math.round(d.temperature_2m_min[0])}° · Rain ${d.precipitation_probability_max[0] ?? 0}%</span>`;
    const DN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    $("#c-fc").innerHTML = d.time.slice(1, 5).map((t, i) => { const k = i + 1, dt = new Date(t + "T12:00");
      return `<div class="fc"><div class="d">${DN[dt.getDay()]}</div>${W_SVG[wInfo(d.weather_code[k])[0]]}<div class="t">${Math.round(d.temperature_2m_max[k])}° <span>${Math.round(d.temperature_2m_min[k])}°</span></div></div>`; }).join("");
    $("#c-sun").textContent = wNow.sr && wNow.ss ? `Sunrise ${wNow.sr}  ·  Sunset ${wNow.ss}` : "";
    $("#c-line").innerHTML = `<span class="ci">${wIco}</span><span>${Math.round(c.temperature_2m)}° · ${esc(desc)}${w.city ? " · " + esc(w.city) : ""}</span>`;
    $("#c-right").hidden = false;
  } catch (_) { if (!wLoaded) { $("#c-right").hidden = true; $("#c-line").innerHTML = ""; } }
}
let saverPreview = false, swallowClick = 0, lastNudge = null;

/* ============================================================ VU meters (while music plays) */
const VU = { sm: new Array(16).fill(0), cp: new Array(16).fill(0), on: false, es: null, raf: 0, v: [0, 0], peak: [0, 0], fv: [0, 0], hold: [0, 0], wl: [], wr: [], sp: [], wh: [], bars: new Array(24).fill(0), cap: new Array(24).fill(0), live: false, tgt: [0, 0], flick: 1, t: 0, preview: false };
const vuPos = (d) => Math.min(1.03, Math.pow(10, d / 20) / 1.413);      // VU dB → 0…1 along the scale (0 VU ≈ 0.71)
const VU_PAL = {
  // the one look now – a warm orange, backlit face like an old amplifier
  amber: { glow: (a) => `rgba(255,140,40,${a})`, edge: "#e9a25c", f0: "#d98739", f1: "#eb9e52", f2: "#f5b467", b0: (a) => `rgba(255,232,196,${a})`, b1: (a) => `rgba(255,186,104,${a})`, b2: (a) => `rgba(255,142,48,${a})`,
    vig: "rgba(85,28,0,.55)", ink: "#21150b", red: "#a8231a", lab: "#5c2e0e", needle: "#120c07", hub: "#2b1c10", frame: "#2b1c11" },
  gold: { glow: (a) => `rgba(255,180,60,${a})`, edge: "#e9c977", f0: "#d9b062", f1: "#efcf7c", f2: "#f7dc8a", b0: (a) => `rgba(255,250,215,${a})`, b1: (a) => `rgba(255,232,150,${a})`, b2: (a) => `rgba(255,205,90,${a})`,
    vig: "rgba(70,35,0,.5)", ink: "#1d1a14", red: "#c0392b", lab: "#5f4a22", needle: "#111", hub: "#2a261f", frame: "#26221c" },
  silver: { glow: (a) => `rgba(200,220,255,${a * .8})`, edge: "#dfe3e8", f0: "#cfd5dc", f1: "#e9edf1", f2: "#f7f9fb", b0: (a) => `rgba(255,255,255,${a})`, b1: (a) => `rgba(245,250,255,${a})`, b2: (a) => `rgba(225,235,250,${a})`,
    vig: "rgba(40,50,70,.4)", ink: "#1b1f26", red: "#c8382c", lab: "#4a525e", needle: "#0c0e12", hub: "#262a31", frame: "#2a2e35" },
  // more faces for the same meter
  cream: { glow: (a) => `rgba(255,214,150,${a * .7})`, edge: "#efe2c4", f0: "#e6d6b2", f1: "#f1e5c8", f2: "#f8efd9", b0: (a) => `rgba(255,248,228,${a})`, b1: (a) => `rgba(255,226,170,${a * .8})`, b2: (a) => `rgba(255,196,120,${a * .7})`,
    vig: "rgba(90,60,20,.4)", ink: "#221a10", red: "#b0281d", lab: "#6a5434", needle: "#14100a", hub: "#2c241a", frame: "#2e261c" },
  blue: { glow: (a) => `rgba(70,150,255,${a * .8})`, edge: "#163a6e", f0: "#0d2a55", f1: "#174483", f2: "#2462b0", b0: (a) => `rgba(190,225,255,${a})`, b1: (a) => `rgba(90,170,255,${a * .8})`, b2: (a) => `rgba(40,110,230,${a * .6})`,
    vig: "rgba(0,8,30,.6)", ink: "#e8f3ff", red: "#ff6b5c", lab: "#a9cdf5", needle: "#ffffff", hub: "#06142a", frame: "#0b1c36" },
  green: { glow: (a) => `rgba(110,255,140,${a * .6})`, edge: "#1d4a25", f0: "#123a1b", f1: "#1d5a29", f2: "#2c7a38", b0: (a) => `rgba(210,255,200,${a})`, b1: (a) => `rgba(120,240,130,${a * .75})`, b2: (a) => `rgba(60,190,80,${a * .55})`,
    vig: "rgba(0,20,5,.6)", ink: "#eaffe6", red: "#ff6b5c", lab: "#a9e5ad", needle: "#ffffff", hub: "#071a0b", frame: "#0f2a14" },
  // two new faces – "Studio" (dark glass, green lamp) and "Ice" (bright blue backlit face)
  studio: { kind: "studio", lamp: ["200,255,190", "90,255,100", "40,200,60", "20,120,30"] },
  ice: { kind: "ice", face: ["#e6f8ff", "#9fe0ff", "#47b4f5", "#1f74c8"] },
  // more colours of the same two faces
  "studio-amber": { kind: "studio", lamp: ["255,236,190", "255,170,60", "220,110,20", "120,50,10"] },
  "studio-blue": { kind: "studio", lamp: ["200,230,255", "80,160,255", "30,90,220", "10,40,120"] },
  "studio-red": { kind: "studio", lamp: ["255,205,195", "255,80,60", "200,30,25", "110,10,10"] },
  "ice-amber": { kind: "ice", face: ["#fff6e0", "#ffd88a", "#f5a53c", "#b8641a"] },
  "ice-green": { kind: "ice", face: ["#eefff0", "#aef5b8", "#4fcf6a", "#1d7a34"] },
  "ice-white": { kind: "ice", face: ["#ffffff", "#f1f3f6", "#cfd6de", "#8f9aa8"] },
  teal: { glow: (a) => `rgba(60,255,200,${a * .6})`, edge: "#0d1c1a", f0: "#06100f", f1: "#0b1a18", f2: "#102623", b0: (a) => `rgba(120,255,225,${a * .5})`, b1: (a) => `rgba(60,230,190,${a * .4})`, b2: (a) => `rgba(30,170,140,${a * .5})`,
    vig: "rgba(0,0,0,.55)", ink: "#8ff7de", red: "#ff6a55", lab: "#58c9b0", needle: "#f4fffb", hub: "#0a1513", frame: "#1c3a35" },
};
function vuMeter(x, fx, fy, fw, fh, v, pk, label, P = VU_PAL.gold, mode = "all") {
  // mode "static" = the face only (drawn once, kept in a picture), "dyn" = lamp, needle and hub on top (every frame)
  const u = fh / 100, rr = fh * .05, fl = mode === "all" ? VU.flick : 1;
  const px = fx + fw / 2, py = fy + fh * 1.02, r = fh * .78, sp = .72, a0 = -Math.PI / 2 - sp, a1 = -Math.PI / 2 + sp;
  if (P.kind) return vuMeter2(x, fx, fy, fw, fh, v, pk, label, P, mode);
  if (mode === "dyn") { x.save(); x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.clip(); vuMeterDyn(x, fx, fy, fw, fh, v, pk, P, u, px, py, r, a0, a1); x.restore(); return; }
  x.save(); x.shadowColor = P.glow(.55 * fl); x.shadowBlur = u * 16; x.fillStyle = P.edge;
  x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.fill(); x.restore();
  x.save(); x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.clip();
  const base = x.createLinearGradient(0, fy, 0, fy + fh); base.addColorStop(0, P.f0); base.addColorStop(.55, P.f1); base.addColorStop(1, P.f2);
  x.fillStyle = base; x.fillRect(fx, fy, fw, fh);
  [.27, .73].forEach((bx) => {   // two bulbs behind the face, at the bottom
    const h = x.createRadialGradient(fx + fw * bx, fy + fh * 1.04, 0, fx + fw * bx, fy + fh * 1.04, fh * .75);
    h.addColorStop(0, P.b0(.95 * fl)); h.addColorStop(.25, P.b1(.7 * fl)); h.addColorStop(.6, P.b2(.25)); h.addColorStop(1, P.b2(0));
    x.fillStyle = h; x.fillRect(fx, fy, fw, fh);
  });
  const vg = x.createRadialGradient(fx + fw / 2, fy + fh * .7, fh * .45, fx + fw / 2, fy + fh * .7, fw * .68);
  vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, P.vig); x.fillStyle = vg; x.fillRect(fx, fy, fw, fh);
  x.lineWidth = u * .7; x.strokeStyle = P.ink; x.beginPath(); x.arc(px, py, r, a0, a0 + (a1 - a0) * vuPos(0)); x.stroke();
  x.lineWidth = u * 2.2; x.strokeStyle = P.red; x.beginPath(); x.arc(px, py, r, a0 + (a1 - a0) * vuPos(0), a1); x.stroke();
  x.textAlign = "center"; x.font = `500 ${u * 5.2}px Inter, UW, sans-serif`;
  [-20, -10, -7, -5, -3, -1, 0, 1, 2, 3].forEach((d) => {
    const a = a0 + (a1 - a0) * vuPos(d), red = d > 0;
    x.strokeStyle = red ? P.red : P.ink; x.lineWidth = u * .6;
    x.beginPath(); x.moveTo(px + Math.cos(a) * r, py + Math.sin(a) * r); x.lineTo(px + Math.cos(a) * (r + u * 6), py + Math.sin(a) * (r + u * 6)); x.stroke();
    x.fillStyle = red ? P.red : P.ink; x.fillText(red ? "+" + d : Math.abs(d), px + Math.cos(a) * (r + u * 12), py + Math.sin(a) * (r + u * 12) + u * 1.8);
  });
  x.font = `500 ${u * 4}px Inter, UW, sans-serif`; x.fillStyle = P.ink; x.fillText("−", fx + fw * .12, fy + fh * .22); x.fillStyle = P.red; x.fillText("+", fx + fw * .88, fy + fh * .22);
  x.fillStyle = P.ink; x.font = `600 ${u * 13}px Georgia, "Times New Roman", serif`; x.fillText("VU", px, fy + fh * .66);
  x.font = `500 ${u * 4.2}px Inter, UW, sans-serif`; x.fillStyle = P.lab; x.fillText(label, px, fy + fh * .76);
  if (mode === "all") vuMeterDyn(x, fx, fy, fw, fh, v, pk, P, u, px, py, r, a0, a1);
  x.restore();
  x.lineWidth = fh * .018; x.strokeStyle = P.frame; x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.stroke();
}
function vuMeterDyn(x, fx, fy, fw, fh, v, pk, P, u, px, py, r, a0, a1) {
  const on = pk > 0;                       // the red lamp lights up for a moment after +2 VU
  x.save(); if (on) { x.shadowColor = "rgba(255,60,30,.9)"; x.shadowBlur = u * 5; }
  x.fillStyle = on ? "#ff3b22" : "#8a2a1a"; x.globalAlpha = on ? 1 : .35; x.beginPath(); x.arc(fx + fw * .9, fy + fh * .62, u * 2.4, 0, 7); x.fill(); x.restore();
  const a = a0 + (a1 - a0) * Math.max(-.02, Math.min(1.03, v)), L = r + u * 8;
  x.strokeStyle = "rgba(70,40,5,.25)"; x.lineWidth = u * 1.1; x.beginPath(); x.moveTo(px + u * 1.4, py); x.lineTo(px + Math.cos(a) * L + u * 2, py + Math.sin(a) * L + u * 2.4); x.stroke();
  x.strokeStyle = P.needle; x.lineWidth = u * .8; x.beginPath(); x.moveTo(px, py); x.lineTo(px + Math.cos(a) * L, py + Math.sin(a) * L); x.stroke();
  x.fillStyle = P.hub; x.beginPath(); x.ellipse(px, fy + fh, fw * .16, fh * .1, 0, Math.PI, 0); x.fill();
}
// the "Studio" and "Ice" faces
function vuMeter2(x, fx, fy, fw, fh, v, pk, label, P, mode) {
  const u = fh / 100, rr = fh * .05, studio = P.kind === "studio", wide = fw / fh;
  // the pivot sits low and the arc is wide, so the scale spreads over the whole width of the long face
  const r = Math.min(fw * .42 / Math.sin(.72), fh * (studio ? .8 : 1.02)), px = fx + fw / 2, py = fy + fh * .2 + r + u * 4, sp = .72, a0 = -Math.PI / 2 - sp, a1 = -Math.PI / 2 + sp;
  // an evened-out scale for these two faces – the numbers spread over the arc instead of bunching at −3…0
  const KP = [[-20, 0], [-10, .17], [-7, .28], [-5, .38], [-3, .49], [-2, .565], [-1, .64], [0, .72], [1, .81], [2, .905], [3, 1]];
  const posK = (d) => { if (d <= -20) return Math.max(-.03, (d + 20) / 40); if (d >= 3) return Math.min(1.03, 1 + (d - 3) / 30);
    for (let i = 1; i < KP.length; i++) if (d <= KP[i][0]) { const [d0, p0] = KP[i - 1], [d1, p1] = KP[i]; return p0 + (p1 - p0) * (d - d0) / (d1 - d0); } return 1; };
  const pos = (d) => a0 + (a1 - a0) * posK(d);
  const P2 = (ang, rad) => [px + Math.cos(ang) * rad, py + Math.sin(ang) * rad];
  if (mode !== "dyn") {
    // frame and bezel
    x.fillStyle = studio ? "#1a1b1e" : "#16191e"; x.beginPath(); x.roundRect(fx - u * 3, fy - u * 3, fw + u * 6, fh + u * 6, rr * 1.4); x.fill();
    x.fillStyle = "#050506"; x.beginPath(); x.roundRect(fx - u * 1.2, fy - u * 1.2, fw + u * 2.4, fh + u * 2.4, rr * 1.1); x.fill();
    x.save(); x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.clip();
    if (studio) {
      const g = x.createLinearGradient(0, fy, 0, fy + fh); g.addColorStop(0, "#2c3034"); g.addColorStop(.55, "#1c2023"); g.addColorStop(1, "#121514");
      x.fillStyle = g; x.fillRect(fx, fy, fw, fh);
      const lamp = x.createRadialGradient(px, fy + fh * .98, 0, px, fy + fh * .98, fh * .62);
      const L = P.lamp; lamp.addColorStop(0, `rgba(${L[0]},.95)`); lamp.addColorStop(.18, `rgba(${L[1]},.75)`); lamp.addColorStop(.5, `rgba(${L[2]},.28)`); lamp.addColorStop(1, `rgba(${L[3]},0)`);
      x.fillStyle = lamp; x.fillRect(fx, fy, fw, fh);
      x.strokeStyle = `rgba(${P.lamp[0]},.35)`; x.lineWidth = u * .5; x.beginPath(); x.arc(px, fy + fh, fh * .27, Math.PI, 0); x.stroke();
    } else {
      const g = x.createRadialGradient(px, fy + fh * .55, fh * .1, px, fy + fh * .55, fw * .7);
      g.addColorStop(0, P.face[0]); g.addColorStop(.3, P.face[1]); g.addColorStop(.7, P.face[2]); g.addColorStop(1, P.face[3]);
      x.fillStyle = g; x.fillRect(fx, fy, fw, fh);
    }
    const ink = studio ? "#f2f4f5" : "#0a1830", red = studio ? "#e5332a" : "#0a1830", font = "Inter, UW, sans-serif";
    // main arc + the 0…+3 zone
    x.strokeStyle = ink; x.lineWidth = u * (studio ? 1.1 : .9); x.beginPath(); x.arc(px, py, r, a0, pos(0)); x.stroke();
    if (studio) { x.strokeStyle = red; x.lineWidth = u * 3.2; x.beginPath(); x.arc(px, py, r + u * 1.6, pos(0), a1); x.stroke(); }
    else { x.fillStyle = "#0a1830"; x.beginPath(); x.arc(px, py, r + u * 7, pos(0), a1); x.arc(px, py, r, a1, pos(0), true); x.closePath(); x.fill(); x.strokeStyle = ink; x.lineWidth = u * .9; x.beginPath(); x.arc(px, py, r, pos(0), a1); x.stroke(); }
    // ticks + numbers
    x.textAlign = "center"; x.font = `${studio ? 500 : 600} ${u * 6}px ${font}`;
    [-20, -10, -7, -5, -3, -2, -1, 0, 1, 2, 3].forEach((d) => {
      const a = pos(d), [x1, y1] = P2(a, r), [x2, y2] = P2(a, r + u * (d === 0 || d === -20 ? 8 : 6));
      x.strokeStyle = d > 0 && studio ? red : ink; x.lineWidth = u * .8; x.beginPath(); x.moveTo(x1, y1); x.lineTo(x2, y2); x.stroke();
      const [tx, ty] = P2(a, r + u * 13); x.fillStyle = studio && d > 0 ? "#f2f4f5" : ink; x.fillText(d > 0 ? "+" + d : String(d).replace("-", studio ? "-" : ""), tx, ty + u * 2);
    });
    for (let d = -20; d <= 3; d += .5) { if (Number.isInteger(d) && [-20, -10, -7, -5, -3, -2, -1, 0, 1, 2, 3].includes(d)) continue;
      if (d < -10 && d % 2) continue; const a = pos(d), [x1, y1] = P2(a, r), [x2, y2] = P2(a, r + u * 3); x.strokeStyle = ink; x.lineWidth = u * .45; x.beginPath(); x.moveTo(x1, y1); x.lineTo(x2, y2); x.stroke(); }
    // the percentage row under the arc
    x.font = `500 ${u * 3.4}px ${font}`; x.fillStyle = studio ? "rgba(240,245,245,.55)" : ink;
    (studio ? [[20, "20"], [50, "50%"], [100, "100%"]] : [[20, "20"], [40, "40"], [60, "60"], [80, "80"], [100, "100"]]).forEach(([pc, tx]) => {
      const d = 20 * Math.log10(pc / 100), a = pos(d), [lx, ly] = P2(a, r - u * 7); x.fillText(tx, lx, ly + u * 1.2);
      if (!studio) { const [dx, dy] = P2(a, r - u * 2.6); x.beginPath(); x.arc(dx, dy, u * .8, 0, 7); x.fill(); }
    });
    if (!studio) for (let pc = 10; pc <= 100; pc += 10) { if (pc % 20 === 0) continue; const a = pos(20 * Math.log10(pc / 100)), [dx, dy] = P2(a, r - u * 2.6); x.fillStyle = ink; x.beginPath(); x.arc(dx, dy, u * .55, 0, 7); x.fill(); }
    // lettering
    x.font = `600 ${u * 6.5}px ${font}`; x.fillStyle = ink; x.textAlign = "left"; x.fillText("VU", fx + fw * .06, fy + fh * .13);
    x.textAlign = "right"; x.fillStyle = studio ? red : ink; x.fillText("VU", fx + fw * .94, fy + fh * .13);
    if (studio) {
      x.font = `500 ${u * 5}px ${font}`; x.fillStyle = "rgba(240,245,245,.85)"; x.textAlign = "left"; if (label) x.fillText(label === "LEFT" ? "Left" : label === "RIGHT" ? "Right" : label, fx + fw * .07, fy + fh * .85);
      x.textAlign = "right"; x.fillText("Peak", fx + fw * .86, fy + fh * .85);
    } else {
      x.textAlign = "center"; x.font = `500 ${u * 5.5}px ${font}`; x.fillText("dB", px, fy + fh * .74);
      if (label) { x.font = `600 ${u * 4}px ${font}`; x.fillText(label === "LEFT" ? "L" : label === "RIGHT" ? "R" : label, px, fy + fh * .86); }
    }
    // glass reflection
    if (!studio) {                         // the Studio face stays clean, no reflection on the glass
    const gl = x.createLinearGradient(0, fy, 0, fy + fh * .45); gl.addColorStop(0, `rgba(255,255,255,${studio ? .08 : .16})`); gl.addColorStop(1, "rgba(255,255,255,0)");
    x.fillStyle = gl; x.beginPath(); x.moveTo(fx, fy); x.lineTo(fx + fw, fy); x.lineTo(fx + fw, fy + fh * .18); x.quadraticCurveTo(px, fy + fh * .42, fx, fy + fh * .3); x.closePath(); x.fill(); }
    const vg = x.createRadialGradient(px, fy + fh * .6, fh * .4, px, fy + fh * .6, fw * .7); vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, studio ? "rgba(0,0,0,.5)" : "rgba(0,20,60,.35)");
    x.fillStyle = vg; x.fillRect(fx, fy, fw, fh);
    x.restore();
    if (mode === "static") return;
  }
  // moving parts: peak lamp, needle, hub
  x.save(); x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.clip();
  if (studio) {
    const on = pk > 0, lx = fx + fw * .91, ly = fy + fh * .835;
    x.save(); if (on) { x.shadowColor = `rgba(${P.lamp[1]},.95)`; x.shadowBlur = u * 6; }
    x.fillStyle = on ? `rgb(${P.lamp[1]})` : "#2c302d"; x.beginPath(); x.arc(lx, ly, u * 2.2, 0, 7); x.fill(); x.restore();
    x.strokeStyle = "rgba(255,255,255,.25)"; x.lineWidth = u * .4; x.beginPath(); x.arc(lx, ly, u * 2.2, 0, 7); x.stroke();
  } else if (pk > 0) {
    x.save(); x.shadowColor = "rgba(255,60,40,.9)"; x.shadowBlur = u * 5; x.fillStyle = "#ff3b22"; x.beginPath(); x.arc(fx + fw * .9, fy + fh * .74, u * 2, 0, 7); x.fill(); x.restore();
  }
  const a = a0 + (a1 - a0) * (v > 0.002 ? posK(20 * Math.log10(v * 1.413)) : -.03), L = r + u * 9;
  if (studio) {
    x.save(); x.shadowColor = "rgba(255,255,255,.5)"; x.shadowBlur = u * 3;
    x.strokeStyle = "#f6f7f2"; x.lineWidth = u * 1.3; x.lineCap = "round"; x.beginPath(); x.moveTo(px + Math.cos(a) * u * 6, py + Math.sin(a) * u * 6); x.lineTo(px + Math.cos(a) * L, py + Math.sin(a) * L); x.stroke(); x.restore();
    x.fillStyle = "#0b0c0d"; x.beginPath(); x.ellipse(px, fy + fh, fw * .085, fh * .085, 0, Math.PI, 0); x.fill();
    x.strokeStyle = "rgba(255,255,255,.18)"; x.lineWidth = u * .5; x.beginPath(); x.ellipse(px, fy + fh, fw * .085, fh * .085, 0, Math.PI, 0); x.stroke();
  } else {
    x.strokeStyle = "rgba(0,20,60,.25)"; x.lineWidth = u * 1; x.beginPath(); x.moveTo(px + u * 1.5, py); x.lineTo(px + Math.cos(a) * L + u * 2, py + Math.sin(a) * L + u * 2.4); x.stroke();
    x.strokeStyle = "#08111f"; x.lineWidth = u * .8; x.beginPath(); x.moveTo(px, py); x.lineTo(px + Math.cos(a) * L, py + Math.sin(a) * L); x.stroke();
  }
  x.restore();
}
/* ---- more VU looks: LED bars, oscilloscope (Marantz style), phase scope, spectrum ---- */
function vuGlass(x, fx, fy, fw, fh, rr) {                   // a soft reflection on the glass
  const g = x.createLinearGradient(0, fy, 0, fy + fh * .5); g.addColorStop(0, "rgba(255,255,255,.09)"); g.addColorStop(1, "rgba(255,255,255,0)");
  x.fillStyle = g; x.beginPath(); x.roundRect(fx, fy, fw, fh * .5, [rr, rr, 0, 0]); x.fill();
}
function vuLed(x, W, H) {
  const wide = W / H > 1.25, m = W * .075, bw = W - 2 * m, bh = wide ? Math.min(H * .22, bw / 9) : Math.min(H * .16, bw / 9), gap = bh * .6;
  const y0 = (H - (2 * bh + gap)) / 2, N = 44, u = bh / 100;
  [0, 1].forEach((ch) => {
    const y = y0 + ch * (bh + gap), v = VU.fv[ch], seg = bw / N;
    x.fillStyle = "#101114"; x.beginPath(); x.roundRect(m - bh * .15, y - bh * .15, bw + bh * .3, bh * 1.3, bh * .18); x.fill();
    for (let i = 0; i < N; i++) {
      const pos = (i + .5) / N, lit = v >= pos, pk = Math.abs(VU.hold[ch] - pos) < .5 / N + .001;
      const col = pos < .6 ? [60, 230, 110] : pos < .8 ? [255, 190, 50] : [255, 70, 50];
      x.fillStyle = lit || pk ? `rgb(${col})` : `rgba(${col},.12)`;
      if (lit || pk) { x.shadowColor = `rgba(${col},.8)`; x.shadowBlur = u * 10; } else x.shadowBlur = 0;
      x.fillRect(m + i * seg + seg * .1, y, seg * .8, bh);
    }
    x.shadowBlur = 0;
    x.fillStyle = "#9aa0aa"; x.font = `600 ${bh * .42}px Inter, UW, sans-serif`; x.textAlign = "right"; x.fillText(ch ? "R" : "L", m - bh * .35, y + bh * .68);
  });
  x.font = `500 ${bh * .24}px Inter, UW, sans-serif`; x.textAlign = "center";
  [-20, -10, -5, 0, 3].forEach((d) => { const px = m + bw * Math.min(1, vuPos(d)); x.fillStyle = d > 0 ? "#ff6a55" : "#8a909a"; x.fillText(d > 0 ? "+" + d : d, px, y0 + 2 * bh + gap + bh * .6); });
}
function vuScopeScreen(x, fx, fy, fw, fh) {
  const rr = Math.min(fw, fh) * .07;
  x.fillStyle = "#06090a"; x.beginPath(); x.roundRect(fx - fh * .035, fy - fh * .035, fw + fh * .07, fh + fh * .07, rr * 1.4); x.fill();      // bezel
  x.save(); x.beginPath(); x.roundRect(fx, fy, fw, fh, rr); x.clip();
  const bg = x.createRadialGradient(fx + fw / 2, fy + fh / 2, fh * .1, fx + fw / 2, fy + fh / 2, fw * .62); bg.addColorStop(0, "#0b2214"); bg.addColorStop(1, "#020805");
  x.fillStyle = bg; x.fillRect(fx, fy, fw, fh);
  return rr;
}
function vuGrid(x, fx, fy, fw, fh, cols, rows) {
  x.lineWidth = Math.max(1, fh * .004); x.strokeStyle = "rgba(90,255,150,.16)";
  for (let i = 1; i < cols; i++) { const px = fx + fw * i / cols; x.beginPath(); x.moveTo(px, fy); x.lineTo(px, fy + fh); x.stroke(); }
  for (let j = 1; j < rows; j++) { const py = fy + fh * j / rows; x.beginPath(); x.moveTo(fx, py); x.lineTo(fx + fw, py); x.stroke(); }
  x.strokeStyle = "rgba(90,255,150,.34)"; x.beginPath(); x.moveTo(fx + fw / 2, fy); x.lineTo(fx + fw / 2, fy + fh); x.moveTo(fx, fy + fh / 2); x.lineTo(fx + fw, fy + fh / 2); x.stroke();
  x.strokeStyle = "rgba(90,255,150,.4)";                                              // little ticks on the centre lines
  for (let i = 0; i <= cols * 5; i++) { const px = fx + fw * i / (cols * 5), t = fh * (i % 5 ? .012 : .022); x.beginPath(); x.moveTo(px, fy + fh / 2 - t); x.lineTo(px, fy + fh / 2 + t); x.stroke(); }
}
function vuTrace(x, pts, alpha, w) {
  x.lineJoin = "round"; x.lineCap = "round";
  [[w * 4, .10], [w * 2, .22], [w * .8, 1]].forEach(([lw, a], k) => {
    x.lineWidth = lw; x.strokeStyle = k === 2 ? `rgba(205,255,220,${alpha})` : `rgba(60,255,130,${a * alpha})`;
    x.beginPath(); pts.forEach(([px, py], i) => (i ? x.lineTo(px, py) : x.moveTo(px, py))); x.stroke();
  });
}
function vuScope(x, W, H) {
  const wide = W / H > 1.25, fw = wide ? Math.min(W * .86, H * 1.9) : W * .88, fh = wide ? H * .78 : Math.min(H * .6, fw * .75), fx = (W - fw) / 2, fy = (H - fh) / 2;
  const rr = vuScopeScreen(x, fx, fy, fw, fh); vuGrid(x, fx, fy, fw, fh, 10, 6);
  const hist = VU.wh;
  hist.forEach((h, k) => {                       // afterglow: older pictures fainter
    const al = [.12, .28, 1][k] || 0, ptsL = [], ptsR = [];
    for (let i = 0; i < h.l.length; i++) { const px = fx + fw * (i / (h.l.length - 1)); ptsL.push([px, fy + fh * .27 - Math.max(-1, Math.min(1, h.l[i] / 127 * 2.4)) * fh * .2]); ptsR.push([px, fy + fh * .73 - Math.max(-1, Math.min(1, h.r[i] / 127 * 2.4)) * fh * .2]); }
    vuTrace(x, ptsL, al, fh * .006); vuTrace(x, ptsR, al, fh * .006);
  });
  x.fillStyle = "rgba(120,255,170,.55)"; x.font = `600 ${fh * .045}px Inter, UW, sans-serif`; x.textAlign = "left"; x.fillText("L", fx + fw * .02, fy + fh * .07); x.fillText("R", fx + fw * .02, fy + fh * .57);
  const vg = x.createRadialGradient(fx + fw / 2, fy + fh / 2, fh * .3, fx + fw / 2, fy + fh / 2, fw * .62); vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,.55)"); x.fillStyle = vg; x.fillRect(fx, fy, fw, fh);
  vuGlass(x, fx, fy, fw, fh, rr); x.restore();
}
function vuXY(x, W, H) {
  const s = Math.min(W * .9, H * .86), fx = (W - s) / 2, fy = (H - s) / 2, rr = vuScopeScreen(x, fx, fy, s, s); vuGrid(x, fx, fy, s, s, 8, 8);
  x.strokeStyle = "rgba(90,255,150,.2)"; x.lineWidth = Math.max(1, s * .004); [.25, .5].forEach((k) => { x.beginPath(); x.arc(fx + s / 2, fy + s / 2, s * k, 0, 7); x.stroke(); });
  x.beginPath(); x.moveTo(fx, fy); x.lineTo(fx + s, fy + s); x.moveTo(fx + s, fy); x.lineTo(fx, fy + s); x.stroke();
  VU.wh.forEach((h, k) => {
    const al = [.1, .25, 1][k] || 0, pts = [];
    for (let i = 0; i < h.l.length; i++) { const L = Math.max(-1, Math.min(1, h.l[i] / 127 * 2.4)), R = Math.max(-1, Math.min(1, h.r[i] / 127 * 2.4)); pts.push([fx + s / 2 + (R - L) * s * .36, fy + s / 2 - (L + R) * s * .36]); }
    vuTrace(x, pts, al, s * .005);
  });
  x.fillStyle = "rgba(120,255,170,.55)"; x.font = `600 ${s * .04}px Inter, UW, sans-serif`; x.textAlign = "center"; x.fillText("L", fx + s * .1, fy + s * .08); x.fillText("R", fx + s * .9, fy + s * .08);
  const vg = x.createRadialGradient(fx + s / 2, fy + s / 2, s * .3, fx + s / 2, fy + s / 2, s * .75); vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,.5)"); x.fillStyle = vg; x.fillRect(fx, fy, s, s);
  vuGlass(x, fx, fy, s, s, rr); x.restore();
}
function vuSpec(x, W, H) {
  const N = 24, m = W * .06, bw = W - 2 * m, bh = H * .72, y0 = (H - bh) / 2 + bh, seg = bw / N;
  for (let i = 0; i < N; i++) {
    const v = VU.bars[i], h = bh * v, px = m + i * seg + seg * .12, w = seg * .76, g = x.createLinearGradient(0, y0, 0, y0 - bh);
    g.addColorStop(0, "#27d27a"); g.addColorStop(.6, "#d8e34a"); g.addColorStop(.85, "#ffae3a"); g.addColorStop(1, "#ff4a3a");
    x.fillStyle = "rgba(255,255,255,.05)"; x.beginPath(); x.roundRect(px, y0 - bh, w, bh, w * .3); x.fill();
    x.fillStyle = g; x.beginPath(); x.roundRect(px, y0 - h, w, Math.max(2, h), w * .3); x.fill();
    x.fillStyle = "#f4f6f8"; x.fillRect(px, y0 - bh * VU.cap[i] - bh * .012, w, bh * .014);
  }
}
/* ---- full-screen spectrum looks ---- */
function spGet(n) {
  const v = [], c = [];
  for (let i = 0; i < n; i++) {
    const f = i / Math.max(1, n - 1) * 15, k = Math.floor(f), t = f - k, k2 = Math.min(15, k + 1);
    v.push(Math.min(1, VU.sm[k] * (1 - t) + VU.sm[k2] * t)); c.push(Math.min(1, VU.cp[k] * (1 - t) + VU.cp[k2] * t));
  }
  return { v, c };
}
let spArt = { url: null, img: null };
function spCoverImg() {
  const url = S.cover || null;
  if (url !== spArt.url) { spArt = { url, img: null }; if (url) { const im = new Image(); im.onload = () => { if (spArt.url === url) spArt.img = im; }; im.src = url; } }
  return spArt.img;
}
function spDraw(x, W, H, st) {
  const u = Math.min(W, H) / 100;
  if (st === "sp-bars") {
    const n = 40, { v, c } = spGet(n), m = W * .03, seg = (W - 2 * m) / n, bh = H * .8, y0 = H * .9, w = seg * .72;
    const g = x.createLinearGradient(0, y0, 0, y0 - bh); g.addColorStop(0, "#27d27a"); g.addColorStop(.6, "#d8e34a"); g.addColorStop(.85, "#ffae3a"); g.addColorStop(1, "#ff4a3a");
    for (let i = 0; i < n; i++) {
      const px = m + i * seg + seg * .14;
      x.fillStyle = "rgba(255,255,255,.05)"; x.beginPath(); x.roundRect(px, y0 - bh, w, bh, u); x.fill();
      x.fillStyle = g; x.beginPath(); x.roundRect(px, y0 - bh * v[i], w, Math.max(2, bh * v[i]), u); x.fill();
      x.fillStyle = "#f4f6f8"; x.fillRect(px, y0 - bh * c[i] - u * 1.6, w, u * 1.1);
    }
  } else if (st === "sp-led") {
    const n = 32, rows = 22, { v, c } = spGet(n), m = W * .03, seg = (W - 2 * m) / n, bh = H * .82, y0 = H * .91, rh = bh / rows;
    for (let i = 0; i < n; i++) {
      const lit = Math.round(v[i] * rows), cap = Math.min(rows - 1, Math.round(c[i] * rows));
      for (let r = 0; r < rows; r++) {
        const f = r / rows, on = r < lit || (r === cap && cap > 0);
        x.fillStyle = on ? (f > .85 ? "#ff3b30" : f > .65 ? "#ffd60a" : "#30d158") : "rgba(255,255,255,.045)";
        x.fillRect(m + i * seg + seg * .1, y0 - (r + 1) * rh + rh * .12, seg * .8, rh * .76);
      }
    }
  } else if (st === "sp-mirror") {
    x.fillStyle = "#050302"; x.fillRect(0, 0, W, H);
    const n = 56, { v } = spGet(n), m = W * .025, seg = (W - 2 * m) / n, cy = H / 2, mh = H * .44, w = seg * .58;
    const g = x.createLinearGradient(0, cy - mh, 0, cy + mh); g.addColorStop(0, "#ffd49a"); g.addColorStop(.5, "#ff8a2a"); g.addColorStop(1, "#ffd49a");
    for (let i = 0; i < n; i++) {                        // the bars mirror each other from the middle, in order from the edges in
      const j = i < n / 2 ? n / 2 - 1 - i : i - n / 2, h = Math.max(u * .8, mh * v[Math.min(n - 1, j * 2)]), px = m + i * seg + (seg - w) / 2;
      x.fillStyle = "rgba(255,130,40,.16)"; x.beginPath(); x.roundRect(px - w * .45, cy - h - u * 1.5, w * 1.9, h * 2 + u * 3, w); x.fill();
      x.fillStyle = g; x.beginPath(); x.roundRect(px, cy - h, w, h * 2, w / 2); x.fill();
    }
    x.fillStyle = "rgba(255,170,90,.22)"; x.fillRect(0, cy - u * .15, W, u * .3);
  } else if (st === "sp-wave") {
    const bg = x.createLinearGradient(0, 0, 0, H); bg.addColorStop(0, "#07091a"); bg.addColorStop(1, "#020308"); x.fillStyle = bg; x.fillRect(0, 0, W, H);
    const n = 48, { v } = spGet(n);
    [[.85, "rgba(107,91,255,.28)", "#6b5bff"], [1, "rgba(56,217,255,.34)", "#38d9ff"]].forEach(([k, fill, line]) => {
      const pts = v.map((a, i) => [i / (n - 1) * W, H * .94 - a * H * .78 * k]);
      x.beginPath(); x.moveTo(0, H);
      pts.forEach(([px, py], i) => { if (!i) return x.lineTo(px, py); const [qx, qy] = pts[i - 1]; x.quadraticCurveTo(qx, qy, (qx + px) / 2, (qy + py) / 2); });
      x.lineTo(W, pts[n - 1][1]); x.lineTo(W, H); x.closePath();
      const g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, fill); g.addColorStop(1, "rgba(0,0,0,0)"); x.fillStyle = g; x.fill();
      x.save(); x.strokeStyle = line; x.lineWidth = u * .9; x.shadowColor = line; x.shadowBlur = u * 4; x.beginPath();
      pts.forEach(([px, py], i) => { if (!i) return x.moveTo(px, py); const [qx, qy] = pts[i - 1]; x.quadraticCurveTo(qx, qy, (qx + px) / 2, (qy + py) / 2); });
      x.lineTo(W, pts[n - 1][1]); x.stroke(); x.restore();
    });
  } else if (st === "sp-vfd") {
    x.fillStyle = "#010404"; x.fillRect(0, 0, W, H);
    const n = 24, rows = 16, { v, c } = spGet(n), m = W * .055, seg = (W - 2 * m) / n, bh = H * .64, y0 = H * .8, rh = bh / rows;
    for (let i = 0; i < n; i++) {
      const lit = Math.round(v[i] * rows), cap = Math.min(rows - 1, Math.round(c[i] * rows));
      for (let r = 0; r < rows; r++) {
        const on = r < lit || (r === cap && cap > 0);
        if (on) { x.fillStyle = "rgba(79,240,220,.18)"; x.fillRect(m + i * seg + seg * .08, y0 - (r + 1) * rh + rh * .05, seg * .84, rh * .9); }
        x.fillStyle = on ? "#4ff0dc" : "rgba(79,240,220,.07)";
        x.fillRect(m + i * seg + seg * .16, y0 - (r + 1) * rh + rh * .2, seg * .68, rh * .6);
      }
    }
    x.fillStyle = "rgba(79,240,220,.6)"; x.font = `${u * 3.6}px ui-monospace, monospace`; x.textAlign = "center";
    ["31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"].forEach((t, k) => x.fillText(t, m + seg / 2 + k / 9 * (W - 2 * m - seg), y0 + u * 7));
    x.font = `${u * 3.2}px ui-monospace, monospace`; x.textAlign = "left"; x.fillText("SPECTRUM ANALYZER", m, H * .1); x.textAlign = "right"; x.fillText("dB", W - m, H * .1);
  } else if (st === "sp-cover") {
    const im = spCoverImg();
    if (im) {
      const key = spArt.url + "|" + W + "x" + H;          // blurred once, not every frame
      if (!spArt.bg || spArt.bg.key !== key) {
        const c = document.createElement("canvas"); c.width = W; c.height = H; const b = c.getContext("2d");
        b.filter = `blur(${Math.round(u * 9)}px) saturate(1.4)`; const s = Math.max(W, H) * 1.3; b.drawImage(im, (W - s) / 2, (H - s) / 2, s, s);
        spArt.bg = { key, c };
      }
      x.drawImage(spArt.bg.c, 0, 0);
    }
    else { const g = x.createLinearGradient(0, 0, W, H); g.addColorStop(0, "#3b1d5c"); g.addColorStop(.5, "#8a2c4a"); g.addColorStop(1, "#d06a2a"); x.fillStyle = g; x.fillRect(0, 0, W, H); }
    x.fillStyle = "rgba(0,0,0,.42)"; x.fillRect(0, 0, W, H);
    const n = 48, { v } = spGet(n), m = W * .025, seg = (W - 2 * m) / n, bh = H * .66, y0 = H * .94, w = seg * .5;
    x.fillStyle = "rgba(255,255,255,.88)";
    for (let i = 0; i < n; i++) { const h = Math.max(w, bh * v[i]); x.beginPath(); x.roundRect(m + i * seg + (seg - w) / 2, y0 - h, w, h, w / 2); x.fill(); }
    x.textAlign = "left"; x.fillStyle = "rgba(255,255,255,.95)"; x.font = `300 ${u * 8}px Inter, UW, sans-serif`; x.fillText(S.title || "", m, H * .16);
    x.fillStyle = "rgba(255,255,255,.7)"; x.font = `400 ${u * 4.6}px Inter, UW, sans-serif`; x.fillText([S.artist, S.album].filter(Boolean).join(" · "), m, H * .16 + u * 7.5);
  }
}
// six meter faces + six full-screen spectrum looks, switched by swiping on the VU screen
const VU_LOOKS = [["amber", "Amber"], ["cream", "Cream"], ["gold", "Gold"], ["silver", "Silver"], ["blue", "Blue"], ["green", "Green"], ["studio", "Studio"], ["studio-amber", "Studio amber"], ["studio-blue", "Studio blue"], ["studio-red", "Studio red"], ["ice", "Ice"], ["ice-amber", "Ice amber"], ["ice-green", "Ice green"], ["ice-white", "Ice white"], ["panel", "Panel yellow"], ["panel-white", "Panel white"], ["panel-blue", "Panel blue"], ["panel-green", "Panel green"],
  ["sp-bars", "Bars"], ["sp-led", "LED blocks"], ["sp-vfd", "Retro display"]];   // Amber mirror, Light wave and Cover colours taken out
const VU_KEYS = VU_LOOKS.map((l) => l[0]);
const vuStyle = () => { const k = (CFG.clock || {}).vu_look; return VU_KEYS.includes(k) ? k : /^sp-/.test(k || "") ? "sp-bars" : "amber"; };
const VU_LIGHT = { amber: "#ff8a2a", cream: "#ffc878", gold: "#ffa630", silver: "#dfe8f2", blue: "#3d8bff", green: "#3dff6a", studio: "#4dff6a", "studio-amber": "#ffaa3c", "studio-blue": "#50a0ff", "studio-red": "#ff5040", ice: "#6fc8ff", "ice-amber": "#ffc060", "ice-green": "#6fe08a", "ice-white": "#e8ecf2", panel: "#ffe7a0", "panel-white": "#eef2f6", "panel-blue": "#7fb4ff", "panel-green": "#8fe08a",
  "sp-bars": "#30d158", "sp-led": "#30d158", "sp-mirror": "#ff8a2a", "sp-wave": "#38d9ff", "sp-vfd": "#3fe8d4", "sp-cover": "#ff8a2a" };
// the needles follow the volume knob – quiet listening = small swings, loud = big ones
const vuVolDb = () => { const v = S.volume >= 0 ? Math.min(100, S.volume) : 70; return 15 * Math.log10(Math.max(v, 1) / 100); };
function vuFrame(now) {
  if (!VU.on) return;
  // the look was changed from a phone (the setting came over the network): the meter data follows at once,
  // not only after a touch – a spectrum look needs the spectrum stream, a needle look the level stream
  if ((vuStyle().startsWith("sp-") ? "spectrum" : "vu") !== VU.esm) vuStream();
  // at most 30 pictures a second and no extra-sharp drawing: the Pi's processor stays free for the music
  // every frame of the screen (60 a second); the steps follow the real time between frames,
  // so everything moves at the same speed as at 30
  const k30 = Math.min(3, now && VU.last ? (now - VU.last) / (1000 / 30) : 1);
  VU.last = now || 0;
  const cv = $("#vu-cv"), dpr = 1, W = cv.clientWidth * dpr, H = cv.clientHeight * dpr;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  const x = cv.getContext("2d"), st = vuStyle();
  VU.t += k30; VU.flick = .96 + Math.random() * .04;
  let tgt = VU.tgt;
  // nothing made up any more: sound that cannot be measured (some AirPlay / Bluetooth), silence, a pause = needles at rest
  if (!VU.live) tgt = [-.02, -.02];
  // music paused or stopped – the needles go to rest, whatever the level stream still says
  // (it can keep sending small noise or the last values for a while after the music stops)
  if (S.state !== "play") tgt = [-.02, -.02];
  for (let i = 0; i < 2; i++) {             // VU ballistics: about 300 ms to settle, the same up and down
    VU.v[i] += (tgt[i] - VU.v[i]) * (1 - Math.pow(1 - .13, k30));
    if (VU.v[i] > vuPos(2)) VU.peak[i] = Math.round(18 / Math.max(.2, k30)); else if (VU.peak[i] > 0) VU.peak[i]--;
    VU.fv[i] += (tgt[i] - VU.fv[i]) * (tgt[i] > VU.fv[i] ? (1 - Math.pow(1 - .45, k30)) : (1 - Math.pow(1 - .14, k30)));        // LED bars: quick up, slower down
    VU.hold[i] = Math.max(VU.fv[i], VU.hold[i] - .006 * k30);
  }
  const w = VU.live && S.state === "play" ? { l: VU.wl, r: VU.wr, sp: VU.sp } : { l: Array(128).fill(0), r: Array(128).fill(0), sp: [] };
  if (st === "scope" || st === "xy") { VU.wh.push({ l: w.l, r: w.r }); if (VU.wh.length > 3) VU.wh.shift(); }
  const sp = w.sp || [];   // stopped = bars down
  for (let i = 0; i < 16; i++) {            // the 16 bands, smoothed: quick up, slower down, a falling cap
    const tv = Math.max(0, Math.min(1, (sp[i] || 0) * (VU.live ? 1 : 1)));
    VU.sm[i] += (tv - VU.sm[i]) * (tv > VU.sm[i] ? (1 - Math.pow(1 - .55, k30)) : (1 - Math.pow(1 - .14, k30)));
    VU.cp[i] = Math.max(VU.sm[i], VU.cp[i] - .007 * k30);
  }
  for (let i = 0; i < 24; i++) {            // 24 bars from 16 bands
    const f = i / 23 * 15, k = Math.floor(f), tt = f - k, tv = ((sp[k] || 0) * (1 - tt) + (sp[Math.min(15, k + 1)] || 0) * tt);
    VU.bars[i] += (tv - VU.bars[i]) * (tv > VU.bars[i] ? (1 - Math.pow(1 - .55, k30)) : (1 - Math.pow(1 - .16, k30)));
    VU.cap[i] = Math.max(VU.bars[i], VU.cap[i] - .008 * k30);
  }
  if (!st.startsWith("panel")) { x.fillStyle = "#08080a"; x.fillRect(0, 0, W, H); }   // a panel covers it all
  if (st.startsWith("sp-")) spDraw(x, W, H, st);
  else if (st === "led") vuLed(x, W, H);
  else if (st === "scope") vuScope(x, W, H);
  else if (st === "xy") vuXY(x, W, H);
  else if (st === "spectrum") vuSpec(x, W, H);
  else if (st.startsWith("panel")) vuPanel(x, W, H, st);
  else {
    const P = VU_PAL[st] || VU_PAL.gold, r = W / H, two = r > 1.25;
    let boxes;
    // small screens (5" 800×480, 7" 1024×600): one big meter over the whole screen, the needle shows L+R together
    const one = deckOne(), ar = P.kind ? 1.7 : 1.45;     // the Studio / Ice faces are wide like real meters
    if (one) {
      const m = Math.round(H * .035), fw = W - 2 * m, fh = P.kind ? Math.min(H - 2 * m, fw / 1.7) : H - 2 * m;
      boxes = [[m, (H - fh) / 2, fw, fh]];
    } else if (two) {
      const gap = W * (P.kind ? .016 : .025), m = W * (P.kind ? .016 : .03), fw = (W - 2 * m - gap) / 2, fh = Math.min(H * (P.kind ? .84 : .8), fw / ar), fy = (H - fh) / 2 - (P.kind ? H * .025 : 0), fx0 = (W - 2 * fw - gap) / 2;
      boxes = [[fx0, fy, fw, fh], [fx0 + fw + gap, fy, fw, fh]];
    } else {                                  // tall screens (phone): one above the other
      const m = W * .06, fw = W - 2 * m, fh = Math.min(fw / ar, (H - 3 * m) / 2), gap = m, fy0 = (H - 2 * fh - gap) / 2;
      boxes = [[m, fy0, fw, fh], [m, fy0 + fh + gap, fw, fh]];
    }
    // the faces (glow, scale, lettering) are drawn once into a picture; every frame only the needles move
    const key = st + "|" + W + "x" + H + "|" + boxes.length;
    if (!VU.face || VU.face.key !== key) {
      const c = document.createElement("canvas"); c.width = W; c.height = H; const fx = c.getContext("2d");
      fx.fillStyle = "#08080a"; fx.fillRect(0, 0, W, H);
      boxes.forEach((b, i) => vuMeter(fx, ...b, 0, 0, one ? "" : i ? "RIGHT" : "LEFT", P, "static"));
      VU.face = { key, c };
    }
    x.drawImage(VU.face.c, 0, 0);
    if (one) vuMeter(x, ...boxes[0], (VU.v[0] + VU.v[1]) / 2, Math.max(VU.peak[0], VU.peak[1]), "", P, "dyn");
    else boxes.forEach((b, i) => vuMeter(x, ...b, VU.v[i], VU.peak[i], "", P, "dyn"));
    if (!one) vuLogo(x, W, H, false);          // one big meter on a small screen fills it: no room for the logo there
  }
  VU.raf = requestAnimationFrame(vuFrame);
}
/* "Backlit panel" – one wide, warm-lit window behind glass with both meters on it, set back into the
   front like a real amplifier: shadowed edges, a glass sheen, needles that throw a soft shadow on the face. */
const PNL_DB = [-40, -30, -24, -18, -12, -6, -3, 0];
function pnlFrac(db) {                              // where a dB value sits along the scale (labels evenly spaced)
  if (db <= PNL_DB[0]) return 0;
  for (let i = 1; i < PNL_DB.length; i++) if (db <= PNL_DB[i]) return (i - 1 + (db - PNL_DB[i - 1]) / (PNL_DB[i] - PNL_DB[i - 1])) / (PNL_DB.length - 1);
  return Math.min(1.1, 1 + (db / 3) * (1 / (PNL_DB.length - 1)));
}
function pnlGeo(bx, by, bw, bh) {                  // one meter inside its part of the window
  // a straight scale line like on a real panel meter; the ticks point at the pivot far below the window
  // the needle turns on the cap at the bottom edge – the ticks point there too
  // the cap's centre sits on the bottom edge: a round cap whose lower half lies behind the edge – only the top half shows
  const cx = bx + bw / 2, py = by + bh * 1.04, yb = by + bh * .5, half = Math.min(bw * .28, bh * .74);   // a bit below the edge
  return { cx, py, yb, bh, bot: by + bh, R: bh, span: Math.atan(half / (py - yb)) };
}
const pnlAng = (q, f) => -Math.PI / 2 - q.span + f * 2 * q.span;
function pnlAt(q, f, y) {                          // where the ray for f crosses the height y
  const a = pnlAng(q, f), d = (q.py - y) / -Math.sin(a);
  return [q.cx + Math.cos(a) * d, y];
}
function pnlWin(W, H) {
  const one = deckOne(), wide = W / H > 1.25;
  if (!wide && !one) {                             // tall screen (phone): one meter (left + right together)
    const fh = Math.min(W / 1.1, H), y0 = H - fh;          // the light fills the screen, the meter stands on the bottom edge
    return [{ x: 0, y: 0, w: W, h: H, meters: [[0, y0, W, fh]] }];
  }
  const m = 0, w = W, h = H, y = 0;              // the whole screen is the meter window, no frame
  if (one) return [{ x: m, y, w, h, meters: [[m, y, w, h]] }];
  return [{ x: m, y, w, h, meters: [[m + w * .03, y, w * .46, h], [m + w * .51, y, w * .46, h]] }];
}
const PNL_PAL = {                                  // four lamp colours
  panel: { lt: [244, 214, 92], f: ["#dfe6dc", "#e6ece3", "#e9e9cf"], cool: "rgba(150,175,160,", nd: "#ff7a1a" },
  "panel-white": { lt: [226, 230, 236], f: ["#e9ebed", "#f1f2f3", "#eceef0"], cool: "rgba(150,155,165,", nd: "#ff7a1a" },
  "panel-blue": { lt: [110, 170, 245], f: ["#dde5ec", "#e5ebf1", "#dfe7ef"], cool: "rgba(150,165,185,", nd: "#ff7a1a" },
  "panel-green": { lt: [120, 210, 120], f: ["#dce6da", "#e3ebe1", "#dde9d8"], cool: "rgba(150,175,150,", nd: "#ff7a1a" } };
// our own "one" logo, printed on the face like the maker's name on a real meter
const PNL_LOGO = new Image(); PNL_LOGO.onload = () => { if (VU.face) VU.face = null; }; PNL_LOGO.src = "logo-one.png";
function pnlLogo(fx, cx, cy, hgt) {
  if (!PNL_LOGO.complete || !PNL_LOGO.naturalWidth) return;
  const w = hgt * PNL_LOGO.naturalWidth / PNL_LOGO.naturalHeight, c = document.createElement("canvas");
  c.width = Math.ceil(w); c.height = Math.ceil(hgt); const x = c.getContext("2d");
  x.drawImage(PNL_LOGO, 0, 0, w, hgt); x.globalCompositeOperation = "source-in"; x.fillStyle = "#5d615c"; x.fillRect(0, 0, w, hgt);   // in the scale's ink colour
  fx.save(); fx.globalAlpha = .7; fx.drawImage(c, cx - w / 2, cy - hgt / 2); fx.restore();
}
function pnlFace(fx, W, H, wins, P) {
  const lc = (t, al) => { const c = P.lt.map((v) => Math.round(v + (255 - v) * t)); return `rgba(${c[0]},${c[1]},${c[2]},${al})`; };   // the lamp colour, t = towards white
  fx.fillStyle = "#0a0a0b"; fx.fillRect(0, 0, W, H);
  wins.forEach((wn, wi) => {
    const { x, y, w, h } = wn, rr = Math.min(w, h) * .025;
    fx.save(); fx.beginPath(); fx.rect(x, y, w, h); fx.clip();
    // the lit face: a cool cream in the middle – the lamps sit behind the edges, so the face is brightest and
    // warmest there and falls off towards the centre; that light at the edges is what gives the box its depth
    let g = fx.createLinearGradient(0, y, 0, y + h);
    g.addColorStop(0, P.f[0]); g.addColorStop(.5, P.f[1]); g.addColorStop(1, P.f[2]);
    fx.fillStyle = g; fx.fillRect(x, y, w, h);
    wn.meters.forEach(([bx, by, bw, bh]) => {
      const gg = fx.createRadialGradient(bx + bw / 2, by + bh * 1.02, bh * .05, bx + bw / 2, by + bh * .9, bw * .62);
      gg.addColorStop(0, lc(.15, .7)); gg.addColorStop(.35, lc(.2, .3)); gg.addColorStop(1, lc(.3, 0));
      fx.fillStyle = gg; fx.fillRect(x, y, w, h);
    });
    let lg = fx.createLinearGradient(x, 0, x + w, 0);   // a faint green cast at the ends, like real lamps through paper
    lg.addColorStop(0, "rgba(150,190,140,.22)"); lg.addColorStop(.5, "rgba(0,0,0,0)"); lg.addColorStop(1, "rgba(160,190,130,.18)");
    fx.fillStyle = lg; fx.fillRect(x, y, w, h);
    // fine circular grain of the paper face
    fx.globalAlpha = .045; fx.strokeStyle = "#5b5a48"; fx.lineWidth = 1;
    wn.meters.forEach(([bx, by, bw, bh]) => { const q = pnlGeo(bx, by, bw, bh); for (let r = q.R * .15; r < q.R * 1.6; r += Math.max(2, bh * .012)) { fx.beginPath(); fx.arc(q.cx, q.py, r, Math.PI, 2 * Math.PI); fx.stroke(); } });
    fx.globalAlpha = 1;
    // scale, ticks, lettering
    wn.meters.forEach(([bx, by, bw, bh], mi) => {
      const q = pnlGeo(bx, by, bw, bh), ink = "#5d615c", red = "#5d615c", fs = Math.max(9, bh * .05);
      const L = (f, y0, y1, col, lw) => { const [x0] = pnlAt(q, f, y0), [x1] = pnlAt(q, f, y1); fx.strokeStyle = col; fx.lineWidth = lw; fx.beginPath(); fx.moveTo(x0, y0); fx.lineTo(x1, y1); fx.stroke(); };
      const n = PNL_DB.length - 1, lw = Math.max(1, bh * .0035);
      const [xa] = pnlAt(q, -.12, q.yb), [xb] = pnlAt(q, 1.12, q.yb);
      fx.strokeStyle = ink; fx.lineWidth = lw; fx.beginPath(); fx.moveTo(xa, q.yb); fx.lineTo(xb, q.yb); fx.stroke();
      fx.font = `400 ${fs}px Inter, system-ui, sans-serif`; fx.textAlign = "center"; fx.textBaseline = "middle";
      PNL_DB.forEach((db, i) => {
        const f = i / n, col = db >= -3 ? red : ink;
        L(f, q.yb - bh * .03, q.yb - bh * .11, col, lw);
        fx.fillStyle = col; fx.fillText(String(db), pnlAt(q, f, q.yb - bh * .16)[0], q.yb - bh * .16);
      });
      // (no half-step ticks – a clean scale)
      fx.fillStyle = ink; fx.font = `500 ${fs * 1.15}px Inter, system-ui, sans-serif`; fx.fillText("dB", q.cx, q.yb + bh * .14);
      const lab = wins.length === 1 && wn.meters.length === 1 ? "" : (mi ? "RIGHT" : "LEFT");
      if (lab) {
        fx.font = `500 ${fs * .8}px Inter, system-ui, sans-serif`; const tw = fx.measureText(lab).width + fs, th = fs * 1.25, ly = by + bh * .18;
        fx.strokeStyle = "rgba(60,62,58,.55)"; fx.lineWidth = 1; fx.beginPath(); fx.roundRect(q.cx - tw / 2, ly - th / 2, tw, th, th / 2); fx.stroke();
        fx.fillStyle = "#4a4c48"; fx.fillText(lab, q.cx, ly + 1);
      }
    });
    // the logo: between the two meters level with LEFT / RIGHT, or above the scale when there is one meter
    if (wn.meters.length > 1) pnlLogo(fx, x + w / 2, y + h * .86, h * .075);   // wide screen: low down between the two caps
    else { const [bx, by, bw, bh] = wn.meters[0]; pnlLogo(fx, bx + bw / 2, by + bh * .2, bh * .085); }
    // measured from the photo: at each side a thin warm lit rim, right inside it a dark band (half the
    // brightness of the middle), then a long soft rise to the bright, cool middle (about a fifth of the width);
    // the top edge lies in a warm shadow that clears over the top fifth; along the bottom a warm yellow glow
    const lin = (x0, y0, x1, y1, stops, rx, ry, rw, rh) => {
      const e = fx.createLinearGradient(x0, y0, x1, y1); stops.forEach(([o, c]) => e.addColorStop(o, c)); fx.fillStyle = e; fx.fillRect(rx, ry, rw, rh); };
    const sw = Math.max(w * .22, h * .3), dk = "40,38,26";
    fx.save(); fx.filter = `blur(${Math.max(1.5, h * .006)}px)`;
    [[x, 1], [x + w, -1]].forEach(([x0, dir]) => {
      const st = [[0, lc(-.15, .9)], [.02, lc(-.05, .6)], [.05, `rgba(${dk},.58)`], [.11, `rgba(${dk},.45)`], [.3, `rgba(${dk},.2)`], [.6, `rgba(${dk},.06)`], [1, `rgba(${dk},0)`]];
      lin(x0, 0, x0 + dir * sw, 0, st, dir > 0 ? x0 : x0 - sw, y, sw, h);
    });
    // the top: also a thin warm rim first, then its shadow
    lin(0, y, 0, y + h * .26, [[0, lc(-.1, .75)], [.035, lc(0, .4)], [.09, `rgba(${dk},.4)`], [.25, `rgba(${dk},.22)`], [.6, `rgba(${dk},.06)`], [1, `rgba(${dk},0)`]], x, y, w, h * .26);
    { // a soft shadow in the middle of the top edge, like on the photo
      fx.save(); fx.translate(x + w / 2, y); fx.scale(1, (h * .34) / (w * .26));
      const tc = fx.createRadialGradient(0, 0, 0, 0, 0, w * .26);
      tc.addColorStop(0, `rgba(${dk},.32)`); tc.addColorStop(.45, `rgba(${dk},.16)`); tc.addColorStop(1, `rgba(${dk},0)`);
      fx.fillStyle = tc; fx.fillRect(-w * .26, 0, w * .52, w * .26); fx.restore(); }
    lin(0, y + h, 0, y + h * .74, [[0, lc(-.05, .7)], [.18, lc(.05, .55)], [.5, lc(.2, .22)], [1, lc(.3, 0)]], x, y + h * .74, w, h * .26);
    fx.restore();
    fx.restore();
  });
}
function pnlNeedle(x, q, v, col) {
  // the needle swings exactly as far as on the other VU meters (the same 0…1 position along the scale)
  const f = Math.max(-.04, Math.min(1.06, v));
  // always the same length – the tip moves on a circle round the cap
  const a0 = pnlAng(q, f), L = q.py - (q.yb - q.bh * .15), tx = q.cx + Math.cos(a0) * L, ty = q.py + Math.sin(a0) * L, lw = Math.max(2, q.bh * .0075);
  x.save(); x.lineCap = "round";
  // its shadow on the face: further away the higher up – the needle stands off the face, lit from the front-left
  // a slim, slightly tapered needle – wider at the cap, fine at the tip – with its shadow right behind it
  const ang = Math.atan2(ty - q.py, tx - q.cx), nx = -Math.sin(ang), ny = Math.cos(ang);
  const wb = lw * 1.9, wt = lw * .35;
  const poly = (dx, dy, k) => { x.beginPath();
    x.moveTo(q.cx + nx * wb * k + dx, q.py + ny * wb * k + dy); x.lineTo(tx + nx * wt * k + dx, ty + ny * wt * k + dy);
    x.lineTo(tx - nx * wt * k + dx, ty - ny * wt * k + dy); x.lineTo(q.cx - nx * wb * k + dx, q.py - ny * wb * k + dy); x.closePath(); x.fill(); };
  x.fillStyle = "rgba(50,40,15,.09)"; poly(q.bh * .006, q.bh * .004, 1.5);
  const ng = x.createLinearGradient(q.cx + nx * wb, q.py + ny * wb, q.cx - nx * wb, q.py - ny * wb);
  ng.addColorStop(0, "#ff9a45"); ng.addColorStop(.5, col || "#ff7a1a"); ng.addColorStop(1, "#d85a0c");
  x.fillStyle = ng; poly(0, 0, 1);
  x.restore();
  return Math.atan2(ty - q.py, tx - q.cx);
}
function pnlHubSprite(q) {                         // the cap, made once: its shadow, and the turned metal disc
  // a round metal cap with lathe rings (turned on a lathe); a bright streak across it turns with the needle
  const r = Math.round(q.bh * .115), pad = Math.round(r * .6), m = r + pad, mk = () => { const c = document.createElement("canvas"); c.width = c.height = 2 * m; return c; };
  const sh = mk(), sx = sh.getContext("2d");
  sx.shadowColor = "rgba(30,40,30,.42)"; sx.shadowBlur = r * .45; sx.shadowOffsetX = r * .12; sx.shadowOffsetY = r * .1;
  sx.fillStyle = "rgba(160,170,170,1)"; sx.beginPath(); sx.arc(m, m, r * .98, 0, 2 * Math.PI); sx.fill();
  // plain and calm, like the photo – a matte light grey disc, only a faint bright edge on top
  const dc = mk(), x = dc.getContext("2d");
  const g = x.createLinearGradient(0, m - r, 0, m + r);
  g.addColorStop(0, "#dfe6e9"); g.addColorStop(.5, "#cfd8dc"); g.addColorStop(1, "#bcc6cb");
  x.fillStyle = g; x.beginPath(); x.arc(m, m, r, 0, 2 * Math.PI); x.fill();
  x.strokeStyle = "rgba(255,255,255,.55)"; x.lineWidth = Math.max(1, r * .025);
  x.beginPath(); x.arc(m, m, r - x.lineWidth / 2, Math.PI * 1.15, Math.PI * 1.85); x.stroke();
  return { sh, c: dc, m };
}
function vuPanel(x, W, H, st) {
  // the Pi draws only the needles every frame – the face below and the caps + glass above are pictures
  // made once (blur and soft shadows each frame brought it down to a few pictures a second)
  const P = PNL_PAL[st] || PNL_PAL.panel, wins = pnlWin(W, H), key = st + "|" + W + "x" + H + "|" + wins.length;
  const ms = []; wins.forEach((wn) => wn.meters.forEach((m) => ms.push({ q: pnlGeo(...m), wn })));
  if (!VU.face || VU.face.key !== key) {
    const c = document.createElement("canvas"); c.width = W; c.height = H; const ox = c.getContext("2d"); pnlFace(ox, W, H, wins, P);
    wins.forEach((wn) => {                      // the glass, in the face picture (a faint sheen – under the needle is fine)
      ox.save(); ox.beginPath(); ox.rect(wn.x, wn.y, wn.w, wn.h); ox.clip();
      const g = ox.createLinearGradient(0, wn.y, 0, wn.y + wn.h * .45); g.addColorStop(0, "rgba(255,255,255,.10)"); g.addColorStop(1, "rgba(255,255,255,0)");
      ox.fillStyle = g; ox.fillRect(wn.x, wn.y, wn.w, wn.h * .45);
      const rg = ox.createLinearGradient(0, wn.y, 0, wn.y + wn.h * .3);
      rg.addColorStop(0, "rgba(255,255,255,0)"); rg.addColorStop(.25, "rgba(255,255,255,.13)"); rg.addColorStop(.6, "rgba(255,255,255,.03)"); rg.addColorStop(1, "rgba(255,255,255,0)");
      ox.fillStyle = rg; ox.beginPath(); ox.moveTo(wn.x, wn.y); ox.lineTo(wn.x + wn.w, wn.y); ox.lineTo(wn.x + wn.w, wn.y + wn.h * .2);
      ox.quadraticCurveTo(wn.x + wn.w / 2, wn.y + wn.h * .32, wn.x, wn.y + wn.h * .2); ox.fill();
      const sx = wn.x + wn.w * .58, sg = ox.createLinearGradient(sx, wn.y, sx + wn.h * .5, wn.y + wn.h);
      sg.addColorStop(0, "rgba(255,255,255,0)"); sg.addColorStop(.5, "rgba(255,255,255,.06)"); sg.addColorStop(1, "rgba(255,255,255,0)");
      ox.fillStyle = sg; ox.beginPath(); ox.moveTo(sx, wn.y); ox.lineTo(sx + wn.w * .08, wn.y); ox.lineTo(sx + wn.w * .08 + wn.h * .5, wn.y + wn.h); ox.lineTo(sx + wn.h * .5, wn.y + wn.h); ox.fill();
      ox.restore();
    });
    VU.face = { key, c, hub: pnlHubSprite(ms[0].q) };
  }
  x.drawImage(VU.face.c, 0, 0);
  const hb = VU.face.hub;
  ms.forEach(({ q, wn }, i) => {
    const a = pnlNeedle(x, q, ms.length === 1 ? (VU.v[0] + VU.v[1]) / 2 : VU.v[i], P.nd);
    // the needle comes out of the round cap (drawn over its foot)
    x.save(); x.beginPath(); x.rect(wn.x, wn.y, wn.w, wn.h); x.clip();
    x.drawImage(hb.sh, q.cx - hb.m, q.py - hb.m);
    x.drawImage(hb.c, q.cx - hb.m, q.py - hb.m); x.restore();
  });
}
function vuStream() {
  try {
    if (VU.es) VU.es.close();
    VU.esm = vuStyle().startsWith("sp-") ? "spectrum" : "vu";      // the spectrum is worked out only when it is shown
    VU.es = new EventSource("api/vu?m=" + VU.esm);
    VU.es.onmessage = (e) => {
      const d = JSON.parse(e.data);
      if (d.l == null) { VU.live = false; return; }
      VU.live = true;
      const ref = -12 - vuVolDb();                                // 0 VU = −12 dBFS of the music at full volume
      const gate = (v) => (v < -62 ? -120 : v);                    // below the noise floor = silence
      VU.tgt = [vuPos(gate(d.l) - ref), vuPos(gate(d.r) - ref)]; if (d.wl) { VU.wl = d.wl; VU.wr = d.wr; } if (d.sp) VU.sp = d.sp;
    };
    } catch (_) {}
}
function showVU(on) {
  if (on === VU.on) return;
  VU.on = on;
  try { lightView(); } catch (_) {}
  $("#vuscr").classList.toggle("on", on); $("#vu-back").hidden = !(on && VU.preview);
  if (on) {
    showVol(false); if (libOpen) openLib(false); if (settingsOpen) closeSettings();
    VU.live = false;
    vuStream();
    cancelAnimationFrame(VU.raf); VU.raf = requestAnimationFrame(vuFrame);
  } else {
    if (VU.es) { VU.es.close(); VU.es = null; }
    cancelAnimationFrame(VU.raf);
  }
}
// on the VU screen a sideways swipe switches the look (like the player looks), a tap goes back
function vuSet(step) {
  const i = VU_KEYS.indexOf(vuStyle()), k = VU_KEYS[(i + step + VU_KEYS.length) % VU_KEYS.length];
  CFG.clock = CFG.clock || {}; CFG.clock.vu_look = k;
  _lv = null; try { lightView(); } catch (_) {}
  if (VU.on && (k.startsWith("sp-") ? "spectrum" : "vu") !== VU.esm) vuStream();
  const el = $("#vu-dots");
  el.innerHTML = VU_KEYS.map((x) => `<i class="${x === k ? "on" : ""}${x.startsWith("sp-") ? " sp" : ""}"></i>`).join("") + `<span>${esc(t(VU_LOOKS.find((l) => l[0] === k)[1]))}</span>`;
  el.classList.add("show"); clearTimeout(vuSet.t); vuSet.t = setTimeout(() => el.classList.remove("show"), 1800);
  post("api/config", { clock: CFG.clock }).catch(() => {});
}
(() => {
  const V = $("#vuscr"); let x0 = null, y0 = 0, t0 = 0;
  V.addEventListener("pointerdown", (e) => { x0 = e.clientX; y0 = e.clientY; t0 = Date.now(); lastTouch = Date.now(); });
  V.addEventListener("pointerup", (e) => {
    if (x0 == null) return;
    const dx = e.clientX - x0, dy = e.clientY - y0; x0 = null; lastTouch = Date.now();
    swallowClick = Date.now() + 600;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.4 && Date.now() - t0 < 1200) return vuSet(dx < 0 ? 1 : -1);
    showVU(false);
    if (VU.preview) { VU.preview = false; setTimeout(() => openSettings("vu"), 0); }
  });
  const leave = () => { swallowClick = Date.now() + 600; lastTouch = Date.now(); showVU(false); if (VU.preview) { VU.preview = false; setTimeout(() => openSettings("vu"), 0); } };
  // a way back that can be seen; and a touch the system took away counts as a tap too, or one could not leave
  $("#vu-back").addEventListener("pointerdown", (e) => { e.stopPropagation(); e.preventDefault(); x0 = null; leave(); });
  V.addEventListener("pointercancel", (e) => { const tap = x0 != null && Math.hypot(e.clientX - x0, e.clientY - y0) < 50; x0 = null; if (tap && VU.on) leave(); });
  // the preview does not stay for ever: after a minute without a touch it is an ordinary VU screen (gone when nothing plays)
  setInterval(() => { if (VU.on && VU.preview && Date.now() - lastTouch > 60000) { VU.preview = false; $("#vu-back").hidden = true; saverCheck(); } }, 5000);
})();
/* the rotary encoder was used: wake the screen and show what changed */
function onNudge(nd) {
  lastTouch = Date.now();
  if (saverOn) showSaver(false);
  // turning the volume keeps the VU meter on screen – the volume bar just shows over it
  if (VU.on && !VU.preview && nd.kind !== "volume") showVU(false);
  if (nd.kind === "home") return goHome();
  if (nd.kind === "volume" && nd.value != null) {
    // the knob: always the big volume bar in the middle of the screen, on every page
    showVol(false); S.volume = nd.value; showHVol(true); hvolUI(nd.value);
    clearTimeout(hvolHide); hvolHide = setTimeout(() => showHVol(false), 2500);
  }
}
document.addEventListener("click", (e) => { if (Date.now() < swallowClick) { e.stopPropagation(); e.preventDefault(); } }, true);
/* into the clock in two light steps: the picture goes dark (one plain black sheet – nearly no work for the Pi), then
   everything underneath is switched off and the clock comes up softly on the black. Before, two full pictures were mixed for
   3 s while the weather was still loading and lists were closing: that stuttered. */
const SVI = { n: 0 };
function saverIn() {
  const n = ++SVI.n, sv = $("#saver"), ok = () => saverOn && SVI.n === n, wait = (ms) => new Promise((r) => setTimeout(r, ms));
  sv.classList.remove("in"); clocks(); specSync();
  const wx = Promise.race([Promise.resolve(loadWeather()).catch(() => {}), wait(3500)]);
  requestAnimationFrame(() => requestAnimationFrame(async () => {
    if (!ok()) return; sv.classList.add("on");
    await wait(1500); await wx; if (!ok()) return;
    document.documentElement.classList.add("SVUP"); await wait(120); if (!ok()) return;
    sv.classList.add("in");
    await wait(2300); if (!ok() || saverPreview) return;
    if (libOpen) openLib(false); if (settingsOpen) closeSettings();
  }));
}
function saverOut() {
  SVI.n++; document.documentElement.classList.remove("SVUP");
  const sv = $("#saver"), n = SVI.n; sv.classList.remove("on"); specSync();
  setTimeout(() => { if (SVI.n === n) sv.classList.remove("in"); }, 700);
}
function showSaver(on) {
  if (on === saverOn) return;
  saverOn = on;
  if (on) { showVol(false); saverIn(); } else saverOut();
  post("api/brightness", { action: on ? "dim" : "restore" }).catch(() => {});
}
function goPlayerAnimated() {
  const go = () => { homeForced = false; if (libOpen) openLib(false); route(); renderPlayer(); };
  const root = document.documentElement;
  if (document.startViewTransition) { root.classList.add("vt-player"); const vt = document.startViewTransition(go); vt.finished.finally(() => root.classList.remove("vt-player")); }
  else { go(); const p = $("#player"); p.classList.remove("np-enter"); void p.offsetWidth; p.classList.add("np-enter"); setTimeout(() => p.classList.remove("np-enter"), 900); }
}
let stbySent = 0;
function saverCheck() {
  if (S.standby) return;                           // standby – nothing on screen
  { const sm = +((CFG.clock || {}).standby_min || 0);           // automatic standby after N minutes of quiet
    if (KIOSK && sm && !smallScr() && S.state !== "play" && !settingsOpen && screen !== "setup" && Date.now() - Math.max(lastPlaying, lastTouch) > sm * 60000 && Date.now() - stbySent > 30000) {
      stbySent = Date.now(); post("api/standby", { on: true }).catch(() => {}); return; } }
  if (saverPreview && saverOn) return;            // the clock preview stays until it is touched (also while music plays)
  if (!KIOSK || screen === "setup") { if (!VU.preview) showVU(false); return showSaver(false); }
  if (fmRunning) { lastTouch = Date.now(); showSaver(false); if (VU.on && !VU.preview) showVU(false); return; }
  if (!CFG.clock.enabled && S.state !== "play") return showSaver(false);
  if (VU.on && !VU.preview && (noVis() || !(CFG.clock && CFG.clock.vu))) showVU(false);
  if (S.state === "play") {
    lastPlaying = Date.now();
    showSaver(false);
    const ap = (CFG.clock && +CFG.clock.auto_player) || 0;           // optional: home/library → player after N s without a touch
    if (ap && !settingsOpen && !libOpen && screen === "home" && S.source && Date.now() - lastTouch > ap * 1000 && !VU.on) goPlayerAnimated();
    const vuAfter = ((CFG.clock && CFG.clock.vu_after) || 60) * 1000;
    if (CFG.clock && CFG.clock.vu && !VU.on && !noVis() && Date.now() - lastTouch > vuAfter) showVU(true);
    return;
  }
  if (VU.on && !VU.preview) showVU(false);       // music stopped: VU off, the clock may follow
  const idle = (CFG.clock.idle_seconds || 120) * 1000;
  if (Date.now() - Math.max(lastPlaying, lastTouch) > idle) showSaver(true);
}
["pointerdown", "keydown", "wheel"].forEach((ev) => document.addEventListener(ev, (e) => {
  lastTouch = Date.now();
  if (VU.on && e.type === "pointerdown" && e.target.closest && e.target.closest("#vuscr")) return;   // the VU screen decides itself (swipe = next look, tap = back)
  if (VU.on && e.type === "keydown" && /^(AudioVolume|VolumeUp|VolumeDown|VolumeMute)/.test(e.key || "")) return;   // volume keys of a remote keep the VU
  if (VU.on) {
    swallowClick = Date.now() + 600;
    showVU(false);
    if (VU.preview) { VU.preview = false; setTimeout(() => openSettings("clock"), 0); }
  }
  if (saverOn) {
    swallowClick = Date.now() + 600;  // the touch that wakes the screen must not press anything underneath
    showSaver(false);
    // leaving the preview: back to the clock settings, not to the player
    if (saverPreview) { saverPreview = false; setTimeout(() => openSettings("clock"), 0); }
  }
}, true));
$("#saver").addEventListener("pointerdown", (e) => { e.stopPropagation(); e.preventDefault(); }, true);
$("#standby").addEventListener("pointerdown", (e) => {          // a touch wakes the player; it presses nothing underneath
  e.stopPropagation(); e.preventDefault(); swallowClick = Date.now() + 800; lastTouch = Date.now();
  document.documentElement.classList.remove("STBY"); S.standby = false;
  post("api/standby", { on: false }).catch(() => {});
}, true);
setInterval(() => { if (saverOn) { clocks(); loadWeather(); } saverCheck(); }, 1000);
// the clock stays still – an LCD does not burn in (clock.shift: true moves it a little again, e.g. for OLED)
setInterval(() => { const el = $("#saver-in"); if (!saverOn || !(CFG.clock || {}).shift) { if (el.style.transform) el.style.transform = ""; return; }
  const x = (Math.random() - .5) * 40, y = (Math.random() - .5) * 24; el.style.transform = `translate(${x}px,${y}px)`; }, 60000);

/* ============================================================ start */
(async function init() {
  try { const c = await api("api/config"); CFG = Object.assign(CFG, c); } catch (_) {}
  try { INFO = await api("api/info"); BOOT_VERSION = INFO.version; } catch (_) {}
  await I18N.set(CFG.wizard_done === false ? I18N.guess() : CFG.language);        // first start: the browser's language
  document.title = CFG.device_name || "Player";
  applyLayout();
  route();
  connect();
  setInterval(async () => {       // settings changed on a phone reach this screen too
    if (settingsOpen) return;
    try { const c = await api("api/config");
      // a display setting changed on a phone (background, icon style, text size…) shows on this screen right away
      const dk = (d) => JSON.stringify(Object.assign({}, d, KIOSK ? {} : { rotation: 0 }));
      const before = dk(CFG.display);
      for (const k of ["clock", "display", "weather", "oled", "light", "services"]) if (c[k]) CFG[k] = c[k];
      if (c.display && dk(c.display) !== before) { const u = ambUrl, ul = $("#amb-" + ambFront).classList.contains("logo"); applyLayout(); if (u) { ambUrl = undefined; setAmbient(u, ul); } powerTick(); } if (c.language && c.language !== I18N.lang && !wz) { CFG.language = c.language; I18N.set(c.language); } } catch (_) {}
  }, 4000);
  // on the setup screen look every 4 s (a plugged-in network cable is noticed at once), else every 15 s
  let infoT = 0;
  setInterval(async () => { if (screen !== "setup" && Date.now() - infoT < 15000) return; infoT = Date.now();
    try { INFO = await api("api/info"); if (screen === "setup" && INFO.wifi && INFO.wifi.connected && !INFO.wifi.hotspot && !setupForced) route(); if (BOOT_VERSION && INFO.version && INFO.version !== BOOT_VERSION) location.reload(); } catch (_) {} }, 4000);
})();
/* tapping the player (cover or an empty part) is the same as "back": radio → stations, own music → its album,
   with the same flying cover as the back button */
$("#player").addEventListener("click", (e) => {
  if (libOpen || screen !== "player" || !S.source) return;
  if (e.target.closest("button, input, a, .p-prog, .p-vol-inline, .p-arm")) return;
  $("#p-back").click();
});
/* own music: open the album that is playing, not the whole library */
async function openNowAlbum() {
  try { ALBUMS = ALBUMS || await api("api/albums"); } catch (_) {}
  const all = Array.isArray(ALBUMS) ? ALBUMS : [];
  const a = all.find((x) => x.album === S.album && x.artist === S.artist) || all.find((x) => S.album && x.album === S.album);
  if (!a) return openLib(true, "albums");
  tab = "albums"; $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === "albums"));
  view = { type: "album", a, parent: null }; $("#list").scrollTop = 0; albFrom = {};
  openLib(true);
}

/* ============================================================ equalizer (10 bands, CamillaDSP on the player) */
let EQS = null, eqSendT = null, eqPollT = null;
const EQ_NAMES = [["flat", "Neutral"], ["custom", "Custom"], ["bass", "Bass"], ["vocal", "Vocal"], ["treble", "Treble"], ["loud", "Quiet listening"]];
const eqF = (f) => (f >= 1000 ? f / 1000 + "k" : String(f));
const eqDb = (g) => (g > 0 ? "+" : g < 0 ? "−" : "") + Math.abs(g).toFixed(Math.abs(g) % 1 ? 1 : 0);
function eqPaintBtn() { ["#b-eq", "#b-eq2"].forEach((q) => $(q).classList.toggle("on", !!(EQS && EQS.enabled))); }
async function eqLoad() { try { EQS = await api("api/eq"); } catch (_) {} eqPaintBtn(); return EQS; }
function eqFoot() {
  const f = $("#eq-foot"); if (!f || !EQS) return;
  const ins = EQS.install || {};
  let left;
  if (EQS.enabled && !EQS.installed) left = ins.state === "error" ? t("Could not install the equalizer") + ": " + (ins.msg || "") : t("Installing the equalizer… (1–2 min, needs internet)");
  else if (!EQS.enabled) left = t("Off: the sound goes to the DAC untouched");
  else left = `${t("Clipping protection")}: <b>${EQS.preamp ? "−" + Math.abs(EQS.preamp).toFixed(1).replace(".", ",") + " dB" : "0 dB"}</b> ${t("automatic pre-gain")}`;
  f.innerHTML = `<span>${left}</span><span>${t("10 bands")} · ±12 dB · ${t("64-bit processing")}</span>`;
}
function eqPaint() {
  const box = $("#eq-box"); if (!box || !EQS) return;
  $$(".eqc", box).forEach((c, i) => {
    const g = EQS.bands[i], top = 50 - g / 12 * 44;
    c.querySelector(".eqk").style.top = top + "%";
    const lo = Math.min(top, 50), hi = Math.max(top, 50);
    Object.assign(c.querySelector(".eql").style, { top: lo + "%", height: (hi - lo) + "%" });
    c.querySelector(".eqv").textContent = eqDb(g);
  });
  $$("#eq-pre button").forEach((b) => b.classList.toggle("on", b.dataset.p === (EQS.preset || "custom")));
  $("#eq-tg").classList.toggle("on", !!EQS.enabled);
  $("#eq-bal").value = EQS.balance || 0;
  $("#eq-balv").textContent = EQS.balance ? (EQS.balance > 0 ? "R " : "L ") + Math.abs(EQS.balance).toFixed(1) + " dB" : "0";
  $("#eq-sub").classList.toggle("on", !!EQS.subsonic); $("#eq-lim").classList.toggle("on", !!EQS.limiter);
  { const L = EQS.loudness || 0, b = $("#eq-loud"); b.classList.toggle("on", L > 0);
    b.textContent = "Loudness: " + t(["Off", "Gentle", "Medium", "Strong"][L]); }
  { const L = EQS.stereo || 0, b = $("#eq-sb"); b.classList.toggle("on", L > 0);
    b.textContent = "Stereo Boost: " + t(["Off", "Light", "Strong", "3D"][L]); b.title = t("Wider, closer stage – voices come forward"); }
  box.classList.toggle("off", !EQS.enabled);
  eqFoot(); eqPaintBtn();
}
function eqSend(patch) {
  clearTimeout(eqSendT);
  eqSendT = setTimeout(async () => { try { const r = await post("api/eq", patch); const keep = EQS.bands, kb = EQS.balance; EQS = r; if (patch.bands) EQS.bands = keep; if ("balance" in patch) EQS.balance = kb; eqPaint(); } catch (e) { toast(e.message); } }, 90);
}
async function eqOpen() {
  if (!EQS) await eqLoad();
  if (!EQS) return toast(t("The equalizer is not available"));
  let d = $("#eqx");
  if (!d) {
    d = document.createElement("div"); d.id = "eqx"; d.className = "eqx";
    d.innerHTML = `<div class="eqp" id="eq-box" role="dialog" aria-modal="true">
      <div class="eqh"><h2>${esc(t("Sound"))}</h2><span class="sp"></span><span class="eq-onl">${esc(t("On"))}</span><button class="tg" id="eq-tg" aria-label="${esc(t("Equalizer on / off"))}"></button><button class="eq-x" id="eq-close" aria-label="Close">${ic("close")}</button></div>
      <div class="eq-pre" id="eq-pre">${EQ_NAMES.map(([k, n]) => `<button data-p="${k}">${esc(t(n))}</button>`).join("")}</div>
      <div class="eq-area"><div class="eq-zero"></div>${EQS.freqs.map((f, i) => `<div class="eqc" data-i="${i}"><span class="eqv"></span><i class="eqt"></i><i class="eql"></i><b class="eqk"></b></div>`).join("")}</div>
      <div class="eq-fq">${EQS.freqs.map((f) => `<span>${eqF(f)}</span>`).join("")}</div>
      <div class="eq-dsp" id="eq-dsp">
        <label class="dsp-bal"><span>${esc(t("Balance"))}</span><em>${esc(t("Left"))}</em><input type="range" id="eq-bal" min="-6" max="6" step="0.5"><em>${esc(t("Right"))}</em><b id="eq-balv"></b></label>
        <button class="dsp-t" id="eq-sub">${esc(t("Subsonic filter (20 Hz)"))}</button>
        <button class="dsp-t" id="eq-lim">${esc(t("Limiter"))}</button>
        <button class="dsp-t" id="eq-loud"></button>
        <button class="dsp-t" id="eq-sb"></button>
      </div>
      <div class="eq-foot" id="eq-foot"></div></div>`;
    document.body.appendChild(d);
    d.addEventListener("click", (e) => { if (e.target === d) eqClose(); });
    $("#eq-close").onclick = eqClose;
    $("#eq-bal").oninput = (e) => { EQS.balance = +e.target.value; eqPaint(); eqSend({ balance: EQS.balance }); };
    $("#eq-bal").ondblclick = () => { EQS.balance = 0; eqPaint(); eqSend({ balance: 0 }); };
    $("#eq-sub").onclick = () => { EQS.subsonic = !EQS.subsonic; eqPaint(); eqSend({ subsonic: EQS.subsonic }); };
    $("#eq-loud").onclick = () => { EQS.loudness = ((EQS.loudness || 0) + 1) % 4; if (EQS.loudness) EQS.enabled = true; eqPaint(); eqSend({ loudness: EQS.loudness }); };
    $("#eq-sb").onclick = () => { EQS.stereo = ((EQS.stereo || 0) + 1) % 4; if (EQS.stereo) EQS.enabled = true; eqPaint(); eqSend({ stereo: EQS.stereo }); };
    $("#eq-lim").onclick = () => { EQS.limiter = !EQS.limiter; eqPaint(); eqSend({ limiter: EQS.limiter }); };
    $("#eq-tg").onclick = () => { EQS.enabled = !EQS.enabled; eqPaint(); eqSend({ enabled: EQS.enabled }); eqPoll();
      // AirPlay 2 cannot carry on over the new sound path – the phone has to pick the player again
      if (S.source === "airplay" && S.state === "play" && CFG.airplay2) setTimeout(() => toast(t("AirPlay 2: choose One Player on your phone again")), 1500); };
    $("#eq-pre").onclick = (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.p === "custom") { EQS.preset = "custom"; eqPaint(); return; }
      EQS.preset = b.dataset.p; EQS.bands = (EQS.presets[b.dataset.p] || EQS.bands).slice(); eqPaint();
      eqSend({ preset: b.dataset.p });
    };
    // drag a band: the whole column is the touch area, the value follows the finger
    $$(".eqc", d).forEach((c) => {
      const i = +c.dataset.i;
      const set = (ev) => {
        const r = c.querySelector(".eqt").getBoundingClientRect();
        let g = (0.5 - (ev.clientY - r.top) / r.height) * 24;
        g = Math.max(-12, Math.min(12, Math.round(g * 2) / 2));
        if (g !== EQS.bands[i]) { EQS.bands[i] = g; EQS.preset = "custom"; eqPaint(); eqSend({ bands: EQS.bands.slice(), preset: "custom" }); }
      };
      c.addEventListener("pointerdown", (ev) => { c.setPointerCapture(ev.pointerId); c.classList.add("drag"); set(ev); });
      c.addEventListener("pointermove", (ev) => { if (c.classList.contains("drag")) set(ev); });
      const up = () => c.classList.remove("drag");
      c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
      c.addEventListener("dblclick", () => { EQS.bands[i] = 0; EQS.preset = "custom"; eqPaint(); eqSend({ bands: EQS.bands.slice(), preset: "custom" }); });
    });
  }
  eqPaint();
  requestAnimationFrame(() => d.classList.add("on"));
  eqPoll();
}
function eqClose() { const d = $("#eqx"); if (d) d.classList.remove("on"); clearTimeout(eqPollT); }
function eqPoll() {          // while installing: follow the progress
  clearTimeout(eqPollT);
  if (!EQS || !EQS.enabled || EQS.installed) return;
  eqPollT = setTimeout(async () => { const keep = EQS.bands; await eqLoad(); if (EQS) EQS.bands = keep; eqPaint(); eqPoll(); }, 3000);
}
$("#b-eq").onclick = eqOpen;
$("#b-eq2").onclick = eqOpen;   // phones (upright) – the side icons are hidden there
eqLoad();

/* ============================================================ touch calibration: tap five crosses, the fit goes to libinput */
async function touchCalibrate() {
  let cur;
  try { cur = (await api("api/touchcal")).matrix; } catch (_) { cur = [1, 0, 0, 0, 1, 0]; }
  const W = innerWidth, H = innerHeight;
  const pts = [[0.08, 0.12], [0.92, 0.12], [0.92, 0.88], [0.08, 0.88], [0.5, 0.5]];
  const d = document.createElement("div"); d.id = "tcal";
  d.innerHTML = `<div class="tc-msg"></div><i class="tc-x"></i><button class="tc-cancel">${esc(t("Cancel"))}</button>`;
  document.documentElement.appendChild(d);        // outside <body>, so a rotated screen does not move the crosses
  const msg = d.querySelector(".tc-msg"), x = d.querySelector(".tc-x");
  const got = [];
  let i = 0;
  const show = () => {
    const [fx, fy] = pts[i];
    x.style.left = fx * W + "px"; x.style.top = fy * H + "px";
    msg.textContent = t("Tap the centre of the cross exactly") + ` (${i + 1} / ${pts.length})`;
  };
  d.querySelector(".tc-cancel").onclick = (e) => { e.stopPropagation(); d.remove(); };
  d.addEventListener("pointerdown", async (e) => {
    if (e.target.classList.contains("tc-cancel")) return;
    e.preventDefault(); e.stopPropagation();
    got.push([e.clientX / W, e.clientY / H]);
    x.classList.add("hit"); setTimeout(() => x.classList.remove("hit"), 150);
    if (++i < pts.length) return show();
    // least squares: expected = A * observed (affine), solved for each output row
    const fit = (col) => {
      let S = [[0, 0, 0], [0, 0, 0], [0, 0, 0]], b = [0, 0, 0];
      got.forEach(([ox, oy], k) => { const v = [ox, oy, 1], y = pts[k][col];
        for (let r = 0; r < 3; r++) { b[r] += v[r] * y; for (let c = 0; c < 3; c++) S[r][c] += v[r] * v[c]; } });
      const det = (m) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
      const D = det(S);
      return [0, 1, 2].map((c) => det(S.map((row, r) => row.map((v, cc) => (cc === c ? b[r] : v)))) / D);
    };
    const [a, b, c] = fit(0), [dd, ee, f] = fit(1);
    // new = correction ∘ current (both 2x3 with an implied 0 0 1 row)
    const m = cur;
    const nm = [a * m[0] + b * m[3], a * m[1] + b * m[4], a * m[2] + b * m[5] + c,
                dd * m[0] + ee * m[3], dd * m[1] + ee * m[4], dd * m[2] + ee * m[5] + f];
    msg.textContent = t("Saving… the screen restarts in a moment");
    x.style.display = "none";
    try { await post("api/touchcal", { matrix: nm }); }
    catch (er) { msg.textContent = er.message; setTimeout(() => d.remove(), 2500); return; }
    setTimeout(() => d.remove(), 6000);
  }, true);
  show();
}


/* ============================================================ "Spectrum" player look
   Bars under the title move with the music (MPD sources: own music, radio, Tidal · Qobuz); with AirPlay and
   Bluetooth the sound can't be measured, so they sway gently while playing. Colour comes from the cover. */
const SPEC = { es: null, raf: 0, sp: null, sd: null, ref: 30, live: false, bars: [], cap: [], t: 0, col: [255, 150, 60], art: "", last: 0 };
function specWanted() {
  return /\bPL-(sbg|full)-/.test(document.documentElement.className) && screen === "player" && !document.hidden && !saverOn && !(typeof VU !== "undefined" && VU.on);
}
function specSync() {
  // the stream is opened and closed by itself, not together with the drawing loop – the loop stopping on its own
  // (leaving the player) left the stream open, and every visit to the player opened one more. After a few the browser
  // had no connections left (it allows 6 to one address) and every list stayed on "Loading…"
  const on = specWanted();
  if (on && !SPEC.es) {
    try {
      SPEC.es = new EventSource("api/vu?m=spectrum");
      SPEC.es.onmessage = (e) => { const d = JSON.parse(e.data); if (d.l != null && d.l > -60) { SPEC.lv = d.l; SPEC.lvT = performance.now(); } if (d.l == null || !d.sp) { SPEC.live = false; return; } SPEC.live = true; SPEC.at = performance.now(); SPEC.sp = d.sp; SPEC.sd = d.sd || null; };
    } catch (_) {}
  } else if (!on && SPEC.es) { try { SPEC.es.close(); } catch (_) {} SPEC.es = null; SPEC.live = false; }
  if (on && !SPEC.raf) SPEC.raf = requestAnimationFrame(specFrame);
  else if (!on && SPEC.raf) { cancelAnimationFrame(SPEC.raf); SPEC.raf = 0; }
}
function specColour() {
  const imgs = ["#cv-a", "#cv-b"].map((q) => $(q)).filter((i) => i && i.complete && i.naturalWidth);
  const img = imgs.sort((a, b) => (+getComputedStyle(b).opacity) - (+getComputedStyle(a).opacity))[0];
  if (!img || img.src === SPEC.art) return;
  SPEC.art = img.src;
  try {
    // the cover's main colour – the strongest colour family of the cover (hue groups weighted by how vivid
    // and how large they are), averaged; grey / black-and-white covers get soft white bars
    const Z = 32, c = document.createElement("canvas"); c.width = c.height = Z; const x = c.getContext("2d");
    x.drawImage(img, 0, 0, Z, Z); const px = x.getImageData(0, 0, Z, Z).data;
    const bins = Array.from({ length: 12 }, () => ({ w: 0, r: 0, g: 0, b: 0 }));
    let vivid = 0;
    for (let i = 0; i < px.length; i += 4) {
      const r = px[i], g = px[i + 1], b = px[i + 2], mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
      const sat = mx ? d / mx : 0, val = mx / 255;
      if (sat < .22 || val < .18 || d < 18) continue;
      let h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; h = (h * 60 + 360) % 360;
      const w = sat * sat * val, k = Math.floor(h / 30) % 12;
      bins[k].w += w; bins[k].r += r * w; bins[k].g += g * w; bins[k].b += b * w; vivid++;
    }
    let best = 0; for (let k = 1; k < 12; k++) if (bins[k].w + .6 * (bins[(k + 11) % 12].w + bins[(k + 1) % 12].w) > bins[best].w + .6 * (bins[(best + 11) % 12].w + bins[(best + 1) % 12].w)) best = k;
    let col;
    if (vivid < Z * Z * .04 || !bins[best].w) col = [235, 232, 225];          // grey covers: soft white bars
    else { const B = bins[best]; col = [B.r / B.w, B.g / B.w, B.b / B.w]; const mx = Math.max(...col) || 1; col = col.map((v) => Math.round(v * 255 / mx)); }
    SPEC.col = col;
  } catch (_) { SPEC.col = [235, 232, 225]; }
}
function specFrame(ts) {
  SPEC.raf = 0;
  if (!specWanted()) return specSync();
  const cv = $("#p-sbg"); if (!cv) return;
  const lk = plLook(), full = lk.startsWith("full-"), look = lk.replace("full-", "sbg-"), light = !full && document.documentElement.classList.contains("TH-light");
  const dpr = window.devicePixelRatio || 1, W = Math.max(1, Math.round(cv.clientWidth * dpr)), H = Math.max(1, Math.round(cv.clientHeight * dpr));
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  if (ts - SPEC.last > 1500) { SPEC.last = ts; specColour(); }
  const wide = cv.clientWidth > 900, mid = cv.clientWidth > 500;
  const N = look === "sbg-led" ? (wide ? 40 : mid ? 30 : 20) : look === "sbg-soft" ? (wide ? 64 : mid ? 44 : 28) : (wide ? 96 : 64);
  const x = cv.getContext("2d"), playing = S.state === "play";
  if (SPEC.bars.length > N) { SPEC.bars.length = N; SPEC.cap.length = N; }
  SPEC.t++;
  while (SPEC.bars.length < N) { SPEC.bars.push(0); SPEC.cap.push(0); }
  // loudness follows the volume knob: quiet = small bars, loud = tall ones (never pinned at the top)
  // gentler – at volume 1 the bars already reach about half, then they grow with the knob
  const vol = S.volume >= 0 ? Math.min(100, S.volume) : 70, volF = vol <= 0 ? 0 : .5 + .5 * Math.pow(vol / 100, .8);
  let sp = SPEC.live && SPEC.sp && performance.now() - (SPEC.at || 0) < 500 ? SPEC.sp : null;   // old data does not stay up
  // AirPlay 2 hands its sound over unevenly (with silent pieces), so the exact spectrum kept stalling –
  // there the bars move by themselves and swell with the music's loudness instead
  const ap2 = false;   // the real spectrum again (the made-up AirPlay 2 movement was not wanted)
  if (ap2) {
    const fr = performance.now() - (SPEC.lvT || 0) < 2000, tg = fr ? Math.max(.25, Math.min(1, ((SPEC.lv || -30) + 45) / 35)) : .5;
    SPEC.env = (SPEC.env || .5) + (tg - (SPEC.env || .5)) * (tg > (SPEC.env || .5) ? .08 : .02);
  }
  if (sp && SPEC.sd && !ap2 && performance.now() - (SPEC.at || 0) < 500) {
    // the music's own loudness is levelled out (loud modern masters would fill every bar): the loudest band of the
    // last seconds sits at ~85 %, everything 32 dB below it at zero
    const m = Math.max(...SPEC.sd);
    SPEC.ref += m > SPEC.ref ? (m - SPEC.ref) * .3 : -.04;
    SPEC.ref = Math.max(SPEC.ref, 6);                        // very quiet music stays low (was 18 – too flat)
    sp = SPEC.sd.map((db) => Math.max(0, (db - (SPEC.ref - 32)) / 32) * .85);
  }
  if (ap2) sp = null;
  const B = sp ? sp.length : 16;
  for (let i = 0; i < N; i++) {
    let tv;
    if (!playing) tv = 0;
    else if (sp) { const f = i / (N - 1) * (B - 1), k = Math.floor(f), tt = f - k; tv = (sp[k] || 0) * (1 - tt) + (sp[Math.min(B - 1, k + 1)] || 0) * tt; }
    else if (true) tv = 0;                                     // no sound to measure = no movement (nothing made up)
    else {                                                     // can't hear it: a calm made-up movement
      const t = SPEC.t * (ap2 ? .075 : .045), p = i / N;
      tv = (.35 + .25 * Math.sin(t + p * 7) + .18 * Math.sin(t * 1.7 - p * 13) + .12 * Math.sin(t * 2.9 + p * 23)) * (1 - p * .45);
      if (ap2) tv = tv * (.5 + .7 * SPEC.env) + .12 * SPEC.env * Math.sin(t * 4.3 + i * 1.7);
    }
    tv = Math.max(0, Math.min(1, tv * volF));
    SPEC.bars[i] += (tv - SPEC.bars[i]) * (tv > SPEC.bars[i] ? .55 : .14);
    SPEC.cap[i] = Math.max(SPEC.bars[i], SPEC.cap[i] - .006);
  }
  x.clearRect(0, 0, W, H);
  // behind the whole player – soft, in the cover's colour (darkened on the light screen so the text stays clear)
  let [r, g, b] = SPEC.col;
  if (light) { const k = r + g + b > 650 ? .35 : .62; r = Math.round(r * k); g = Math.round(g * k); b = Math.round(b * k); }   // same colour, deeper
  // on the full cover: a lighter tint of its colour (else orange bars vanish on an orange cover), at most up to the middle
  if (full) { r = Math.round(r * .5 + 128); g = Math.round(g * .5 + 128); b = Math.round(b * .5 + 128); }
  const rgba = (a) => `rgba(${r},${g},${b},${a})`, A = light ? .75 : 1;
  if (look === "sbg-led") {                                   // LED segments over the whole width, like a hi-fi display
    const bw = W / N, gp = bw * .22, sh = H / 34, top = full ? .5 : .85, a0 = full ? .22 : .16, a1 = full ? .16 : .10;
    for (let i = 0; i < N; i++) {
      const n = Math.floor(SPEC.bars[i] * H * top / sh);
      for (let k = 0; k < n; k++) { x.fillStyle = rgba((a0 + a1 * (k / Math.max(1, n))) * A); x.fillRect(i * bw + gp / 2, H - (k + 1) * sh + sh * .18, bw - gp, sh * .64); }
      if (playing) { const pk = Math.floor(SPEC.cap[i] * H * top / sh); x.fillStyle = rgba((full ? .6 : .38) * A); x.fillRect(i * bw + gp / 2, H - (pk + 1) * sh + sh * .3, bw - gp, sh * .35); }
    }
  } else if (look === "sbg-soft") {                           // soft bars from the bottom, fading upwards
    const bw = W / N;
    for (let i = 0; i < N; i++) {
      const hh = Math.max(2 * dpr, SPEC.bars[i] * H * (full ? .5 : .7));
      const gr = x.createLinearGradient(0, H, 0, H - hh); gr.addColorStop(0, rgba((full ? .62 : .34) * A)); if (full) gr.addColorStop(.6, rgba(.3)); gr.addColorStop(1, rgba(0));
      x.fillStyle = gr; x.fillRect(i * bw + bw * .18, H - hh, bw * .64, hh);
    }
  } else {                                                    // a wave through the middle, mirrored
    const mid = H * .55; x.beginPath(); x.moveTo(0, mid);
    for (let i = 0; i < N; i++) x.lineTo(i / (N - 1) * W, mid - SPEC.bars[i] * H * .28);
    for (let i = N - 1; i >= 0; i--) x.lineTo(i / (N - 1) * W, mid + SPEC.bars[i] * H * .18);
    x.closePath(); const gr = x.createLinearGradient(0, 0, W, 0); gr.addColorStop(0, rgba(.22 * A)); gr.addColorStop(1, rgba(.10 * A)); x.fillStyle = gr; x.fill();
  }
  SPEC.raf = requestAnimationFrame(specFrame);
}
document.addEventListener("visibilitychange", () => { try { specSync(); } catch (_) {} });
setInterval(() => { try { specSync(); } catch (_) {} }, 1000);


/* ============================================================ the small "now playing" card can float
   Hold a finger on it (½ s) and drag: it stays where it is dropped, on every page (home, library, settings), on
   this screen. Dropped at the top edge it goes back into its place; dragged down to the bottom edge it shrinks to
   just the cover in the bottom-right corner (a touch brings the card back). The player itself doesn't show it. */
// only the small cover in a corner while music plays (no cards – they made the screen slow).
// Hold a finger on it (½ s) and drag it anywhere; it stays there (also after a restart). A touch opens the player.
var FC = (() => { try { const o = JSON.parse(localStorage.getItem("uw-fmini") || "{}"); return { mode: "mini", x: o.x, y: o.y, hid: !!o.hid }; } catch (_) { return { mode: "mini" }; } })();
function fcSave() { try { localStorage.setItem("uw-fmini", JSON.stringify({ x: FC.x, y: FC.y, hid: FC.hid })); } catch (_) {} }
function fcClamp() {
  const c = $("#f-now"), w = c.offsetWidth || 84, h = c.offsetHeight || 84;
  FC.x = Math.max(6, Math.min(innerWidth - w - 6, FC.x)); FC.y = Math.max(6, Math.min(innerHeight - h - 6, FC.y));
}
function floatSync() {
  const html = document.documentElement, c = $("#f-now");
  if (!c) return;
  html.classList.remove("FC-float"); html.classList.add("FC-mini");
  const onPlayer = screen === "player" && !libOpen && !settingsOpen;
  // a card again (cover, title, previous / play / next, ✕, hide). It stays while the music is paused, so that it can go on
  // from there – but not after a restart, and not once the music was stopped
  if (S.state === "play") FC.seen = true; else if (S.state !== "pause") FC.seen = false;
  const show = !!S.source && FC.seen && !chipOff && !onPlayer && !(typeof VU !== "undefined" && VU.on) && !saverOn;
  const ln = $("#f-line"); ln.hidden = !(show && FC.hid);
  if (show && !FC.hid) {
    const k = [S.title, S.artist, S.album, S.station_name, S.cover, S.logo, S.state, S.source, S.length, I18N.lang].join("|");
    if (c.hidden || FC.k !== k) {
      FC.k = k; paintNowChip("f");
      const skip = !(S.source === "phono" || S.source === "aux" || (S.source === "radio" && (S.length || 0) <= 1));
      $$('[data-f="previous"], [data-f="next"]', c).forEach((b) => { b.disabled = !skip; });
      $("#f-play").innerHTML = ic(S.state === "play" ? "pause" : "play");
    }
  }
  c.hidden = !show || FC.hid;
  c.classList.toggle("paused", S.state !== "play");
  if (FC.x != null && FC.y != null) { fcClamp(); c.style.setProperty("left", FC.x + "px", "important"); c.style.setProperty("top", FC.y + "px", "important"); c.style.right = c.style.bottom = "auto"; }
  else { c.style.removeProperty("left"); c.style.removeProperty("top"); c.style.right = c.style.bottom = ""; }
}
(function () {
  let tm = null, drag = null, sx = 0, sy = 0;
  const f = $("#f-now"), ln = $("#f-line");
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  // the way to the line at the top of the screen and back
  const away = () => { const q = f.getBoundingClientRect(); return `translate(${innerWidth / 2 - q.left - q.width / 2}px, ${-q.top - q.height / 2}px) scale(.25)`; };
  const EA = { duration: 280, easing: "cubic-bezier(.3,.7,.2,1)" };
  f.addEventListener("click", (e) => {
    const b = e.target.closest("[data-f]"); if (!b) return;
    e.stopImmediatePropagation(); const k = b.dataset.f;
    if (k === "hide") {
      const done = () => { FC.hid = true; fcSave(); floatSync(); };
      if (still()) return done();
      f.animate([{ transform: "none", opacity: 1 }, { transform: away(), opacity: 0 }], EA).onfinish = done; return;
    }
    if (k === "stop") { chipOff = "x"; chipStopped = false; chipOffSave(); FC.seen = false; floatSync(); cmd("stop"); return; }
    if (k === "toggle") { S.state = S.state === "play" ? "pause" : "play"; floatSync(); }
    cmd(k);
  });
  ln.onclick = () => { FC.hid = false; fcSave(); FC.k = ""; floatSync(); if (!still() && !f.hidden) f.animate([{ transform: away(), opacity: 0 }, { transform: "none", opacity: 1 }], EA); };
  const end = () => { clearTimeout(tm); tm = null; };
  f.style.touchAction = "none";
  f.addEventListener("contextmenu", (ev) => ev.preventDefault());
  // on the touch screen a long press on the picture started the browser's own image drag / menu and
  // cancelled ours – the picture now ignores touches, and touch events are handled as well as pointer events
  f.addEventListener("dragstart", (ev) => ev.preventDefault());
  const hold = (x, y, id) => {
    sx = x; sy = y; end();
    tm = setTimeout(() => {
      tm = null;
      const r = f.getBoundingClientRect();
      swallowClick = Date.now() + 900;
      drag = { dx: sx - r.left, dy: sy - r.top };
      f.classList.add("dragging");
      if (id != null) try { f.setPointerCapture(id); } catch (_) {}
      if (navigator.vibrate) try { navigator.vibrate(15); } catch (_) {}
    }, 450);
  };
  const move = (x, y, ev) => {
    if (tm && Math.hypot(x - sx, y - sy) > 22) end();     // moved before the hold: a normal touch
    if (!drag) return;
    if (ev.cancelable) ev.preventDefault();
    FC.x = x - drag.dx; FC.y = y - drag.dy; fcClamp();
    f.style.setProperty("left", FC.x + "px", "important"); f.style.setProperty("top", FC.y + "px", "important"); f.style.right = f.style.bottom = "auto";
  };
  f.addEventListener("pointerdown", (ev) => hold(ev.clientX, ev.clientY, ev.pointerId));
  f.addEventListener("touchstart", (ev) => { if (ev.touches.length === 1 && !tm && !drag) hold(ev.touches[0].clientX, ev.touches[0].clientY, null); }, { passive: true });
  addEventListener("pointermove", (ev) => move(ev.clientX, ev.clientY, ev), { passive: false });
  addEventListener("touchmove", (ev) => { if (ev.touches.length) move(ev.touches[0].clientX, ev.touches[0].clientY, ev); }, { passive: false });
  const drop = () => {
    end();
    if (!drag) return;
    drag = null;
    swallowClick = Date.now() + 500;
    f.classList.remove("dragging");
    fcSave(); floatSync();
  };
  addEventListener("pointerup", drop); addEventListener("touchend", drop); addEventListener("touchcancel", drop);
  // pointercancel: ignored – the browser taking over the touch must not end our hold or drag (touchend ends it)
  f.addEventListener("click", () => { homeForced = false; settingsOpen = false; openLib(false); route(); renderPlayer(); });
  addEventListener("resize", () => floatSync());
  setInterval(() => { try { floatSync(); } catch (_) {} }, 700);
})();


/* ============================================================ own colour picker (touch: no keyboard)
   A rainbow bar for the colour and a bar for how strong it is; the LED strip shows the colour while you slide. */
function colourPicker(start, done) {
  const hex2hsv = (h) => { const n = parseInt((h || "#ff7a1a").slice(1), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn; let hu = 0;
    if (d) hu = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [Math.round(((hu * 60) + 360) % 360), Math.round((mx ? d / mx : 0) * 100)]; };
  const hsv2hex = (h, s) => { s /= 100; const f = (n) => { const k = (n + h / 60) % 6; return 1 - s * Math.max(0, Math.min(k, 4 - k, 1)); };
    return "#" + [f(5), f(3), f(1)].map((x) => Math.round(x * 255).toString(16).padStart(2, "0")).join(""); };
  let [h, sat] = hex2hsv(start);
  const box = document.createElement("div");
  box.className = "ucolp";
  box.innerHTML = `<div class="ucolp-in">
    <div class="ucolp-prev"></div>
    <div class="ucolp-l">${esc(t("Colour"))}</div><input type="range" class="ucolp-h" min="0" max="359" value="${h}">
    <div class="ucolp-l">${esc(t("Colour strength"))}</div><input type="range" class="ucolp-s" min="0" max="100" value="${sat}">
    <div class="ucolp-b"><button class="pill" data-a="x">${esc(t("Cancel"))}</button><button class="pill on" data-a="ok">OK</button></div></div>`;
  document.body.appendChild(box);
  const hR = box.querySelector(".ucolp-h"), sR = box.querySelector(".ucolp-s"), pv = box.querySelector(".ucolp-prev");
  let tm = null;
  const paint = () => {
    h = +hR.value; sat = +sR.value; const col = hsv2hex(h, sat);
    pv.style.background = col;
    sR.style.background = `linear-gradient(90deg, #fff, ${hsv2hex(h, 100)})`;
    clearTimeout(tm); tm = setTimeout(() => post("api/light/test", { color: col }).catch(() => {}), 120);   // the strip shows it right away
  };
  hR.oninput = sR.oninput = paint; paint();
  box.onclick = (e) => {
    const a = e.target.closest("[data-a]"); if (!a && e.target !== box) return;
    if (a && a.dataset.a === "ok") done(hsv2hex(h, sat));
    box.remove();
  };
}

/* ============================================================ tone controls (bass / treble) */
let toneHide, toneSendT, TONE = { bass: 0, treble: 0 };
function toneUI() {
  $$("#tone .tone-r").forEach((r) => {
    const v = TONE[r.dataset.k] | 0, p = 50 + v * 5;
    r.querySelector("b").style.left = p + "%";
    Object.assign(r.querySelector("i").style, { left: Math.min(p, 50) + "%", width: Math.abs(p - 50) + "%" });
    r.querySelector(".tone-v").textContent = (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v) + " dB";
  });
  $("#b-tone").classList.toggle("on", !!(TONE.bass || TONE.treble));
  const n = $("#tone-note");
  if (n) n.textContent = (TONE.bass || TONE.treble) && EQS && EQS.enabled && !EQS.installed ? t("Installing the equalizer… (1–2 min, needs internet)") : "";
}
function toneTimer() { clearTimeout(toneHide); toneHide = setTimeout(() => showTone(false), 6000); }
async function showTone(on) {
  $("#tone").classList.toggle("on", on); clearTimeout(toneHide);
  if (!on) return;
  $("#tone .tone-h span").textContent = t("Tone"); $("#tone-reset").textContent = t("Reset");
  $$("#tone .tone-l").forEach((l) => { l.textContent = t(l.closest(".tone-r").dataset.k === "bass" ? "Bass" : "Treble"); });
  toneUI(); toneTimer();
  const e = await eqLoad();
  if (e) { TONE = { bass: e.bass | 0, treble: e.treble | 0 }; toneUI(); }
}
function toneSend() {
  clearTimeout(toneSendT);
  toneSendT = setTimeout(async () => {          // after the finger stops: switching the processor on / off restarts the player
    try { EQS = await post("api/eq", { bass: TONE.bass, treble: TONE.treble }); eqPaintBtn(); toneUI(); } catch (e) { toast(e.message); }
  }, 450);
}
$("#b-tone").onclick = (e) => { e.stopPropagation(); showVol && volOpen && showVol(false); showTone(!$("#tone").classList.contains("on")); };
$("#tone").addEventListener("pointerdown", (e) => { if (e.target.id === "tone") showTone(false); });
$("#tone-reset").onclick = () => { TONE = { bass: 0, treble: 0 }; toneUI(); toneSend(); toneTimer(); };
$$("#tone .ttrack").forEach((tr) => {
  const k = tr.closest(".tone-r").dataset.k; let drag = false;
  const at = (e) => {
    const r = tr.getBoundingClientRect();
    const v = Math.round((Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) - 0.5) * 20);
    if (v !== TONE[k]) { TONE[k] = v; toneUI(); toneSend(); }
    toneTimer();
  };
  tr.addEventListener("pointerdown", (e) => { drag = true; tr.setPointerCapture(e.pointerId); at(e); });
  tr.addEventListener("pointermove", (e) => drag && at(e));
  tr.addEventListener("pointerup", () => (drag = false));
  tr.addEventListener("pointercancel", () => (drag = false));
});
eqLoad().then((e) => { if (e) { TONE = { bass: e.bass | 0, treble: e.treble | 0 }; toneUI(); } });


// the cassette-deck meters were taken out again; small screens (5" 800×480, 7" 1024×600) show one big meter
const deckOne = () => innerWidth <= 1100 && innerHeight <= 640 && innerWidth > innerHeight;

/* the "one" logo under the VU meters – engraved into the aluminium of the cassette-deck meters,
   very faint under the classic ones. Off with Settings → Display → One logo. */
const VU_LOGO = new Image(); VU_LOGO.src = "logo-one.png";
let vuLogoW = null;
function vuLogo(x, W, H, deck) {
  if ((CFG.display || {}).logo === false || !VU_LOGO.complete || !VU_LOGO.naturalWidth) return;
  const small = deckOne(), h = Math.round(small ? Math.max(12, H * .028) : Math.max(14, H * .037));
  const w = Math.round(h * VU_LOGO.naturalWidth / VU_LOGO.naturalHeight), X = Math.round((W - w) / 2);
  const Y = Math.round(H - h - (small ? H * .012 : H * .03));
  if (deck) {
    if (!vuLogoW || vuLogoW.h !== h) {          // a white copy once – drawn like an engraving on the metal
      const c = document.createElement("canvas"); c.width = w; c.height = h + 2; const g = c.getContext("2d");
      g.drawImage(VU_LOGO, 0, 1, w, h); g.globalCompositeOperation = "source-in"; g.fillStyle = "#fff"; g.fillRect(0, 0, w, h + 2);
      vuLogoW = { h, c };
    }
    x.save(); x.globalAlpha = .35; x.filter = "brightness(0)"; x.drawImage(vuLogoW.c, X, Y - 1); x.filter = "none";
    x.globalAlpha = .55; x.drawImage(vuLogoW.c, X, Y); x.restore();
  } else {
    x.save(); x.globalAlpha = .4; x.drawImage(VU_LOGO, X, Y, w, h); x.restore();
  }
}
