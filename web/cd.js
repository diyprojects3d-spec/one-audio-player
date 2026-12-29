"use strict";
/* CD drive (server/cd.py) – the page of the disc: play, copy into the library, eject; its card on the home screen
   is only there while a drive is plugged in. */
const CDP = (() => {
  let d = null, rev = -1, tm = 0, seen = null;
  const gb = (b) => b > 1e10 ? Math.round(b / 1e9) + " GB" : (b / 1e9).toFixed(1) + " GB";
  const mine = () => S && S.source === "cd";
  const cur = () => mine() && d && d.id && S.cdn != null ? S.cdn : -1;
  const ring = (p) => `<svg class="cd-ring" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="9" pathLength="100" stroke-dasharray="${p} 100"/></svg>`;
  const copying = () => d && d.job.state === "copy";
  const left = (s) => s > 90 ? t("about %s min").replace("%s", Math.round(s / 60)) : s ? t("less than 2 min") : "";
  function status() {
    if (copying()) return `<b>${esc(t("Copying %a of %b").replace("%a", d.job.n).replace("%b", d.job.of))}</b>${d.job.eta ? " · " + esc(left(d.job.eta)) : ""}`;
    if (d.job.state === "error") return `<b class="bad">${esc(t(d.job.error))}</b>`;
    if (d.copied) return `<b>${ic("check")}${esc(t("In your library"))}</b>`;
    if (d.looking) return `${esc(t("Looking for the names …"))}`;
    return "";
  }
  const mark = (i) => {
    const j = d.job, bad = j.bad && j.bad[i];
    if (j.done.includes(i) || (d.copied && !copying())) return bad ? `<span class="cd-warn" data-cdw="${bad}">!</span>` : ic("check");
    return copying() && j.n === i + 1 ? ring(songPct()) : "";
  };
  // how far the song that is being copied is: from the whole disc's percent
  function songPct() {
    const T = d.tracks.reduce((n, x) => n + x.time, 0), before = d.tracks.slice(0, d.job.n - 1).reduce((n, x) => n + x.time, 0), len = (d.tracks[d.job.n - 1] || {}).time || 1;
    return Math.max(4, Math.min(98, Math.round((d.job.prog / 100 * T - before) / len * 100)));
  }
  const btns = (cls, txt) => [["play", "play", "Play"], ["copy", "download", "Copy CD"], ["eject", "eject", "Eject"]].map(([k, i, n]) =>
    `<button class="${cls}" data-cd="${k}" aria-label="${esc(t(n))}">${ic(i)}${txt ? `<span>${esc(t(n))}</span>` : ""}</button>`).join("");
  function draw(ul) {
    clearTimeout(tm);
    if (d.state !== "ready") {
      ul.classList.remove("album");
      const m = { reading: "Reading the CD …", data: "This is not an audio CD.", bad: "This CD can't be read. It may be copy-protected.", open: "Put an audio CD into the drive.", empty: "Put an audio CD into the drive.", none: "There is no CD drive." }[d.state] || "";
      ul.innerHTML = `<li class="empty cd-none">${ic("cd")}<p>${esc(t(m))}</p>${d.state === "data" || d.state === "bad" ? `<button class="pill" data-cd="eject">${ic("eject")}${esc(t("Eject"))}</button>` : ""}</li>`;
      $("#ah-bg") && $("#ah-bg").classList.remove("on");
      return;
    }
    const name = d.album || t("Unknown CD"), total = d.tracks.reduce((n, x) => n + x.time, 0);
    const meta = [d.year, d.tracks.length + (d.tracks.length === 1 ? " track" : " tracks"), fmtT(total)].filter(Boolean).map(esc).join(" · ");
    const cv = d.cover || "", B = badge("disc", "", "");
    ul.classList.add("album");
    ul.innerHTML = `<li class="alb-hero"><div class="ah-art">${ic("cd")}${cv ? `<img src="${esc(cv)}" alt="" onerror="this.remove()">` : ""}<div class="cd-st cd-top"></div><div class="ah-ov">${btns("ah-rb")}</div></div>
      <div class="ah-vt">${esc(name)}</div>
      <div class="ah-tx"><div class="ah-t">${esc(name)}${B}</div><div class="ah-a">${esc(d.artist)}</div><div class="ah-m">${meta}</div><div class="cd-st"></div><div class="cd-bar"><i></i></div><div class="ah-b">${btns("pill", 1)}</div></div></li>
      <li class="ah-head"><div class="ah-t">${esc(name)}${B}<button class="cd-ed" data-cd="names" aria-label="${esc(t("Change the names"))}">${ic("edit")}</button></div><div class="ah-hm">${[esc(d.artist), meta].filter(Boolean).join(" · ")}</div></li>`
      + d.tracks.map((x, i) => `<li data-cdt="${i}"><span class="n">${x.n}</span>${thumb(cv, "note")}<div class="tx"><div class="a"><span class="tt">${esc(x.title || t("Track %s").replace("%s", x.n))}</span></div><div class="b">${esc(x.artist)}</div></div><span class="d">${fmtT(x.time)}</span><span class="cd-m"></span></li>`).join("")
      + `<li class="cd-names"><button class="pill sm" data-cd="names">${ic("edit")}${esc(t("Change the names"))}</button></li>`;
    if (cv) ahBack(cv); else if ($("#ah-bg")) $("#ah-bg").classList.remove("on");
    sync(); albAnim();
  }
  function sync() {                                  // only what changes while it plays or copies
    const ul = $("#list"); if (tab !== "cd" || !d || d.state !== "ready" || !ul) return;
    const c = cur(), pl = c >= 0 && S.state === "play", h = status();
    $$("[data-cdt]", ul).forEach((li) => {
      const i = +li.dataset.cdt; li.classList.toggle("cur", i === c);
      const m = $(".cd-m", li), k = mark(i); if (m._h !== k) { m._h = k; m.innerHTML = k; }
    });
    ul.classList.toggle("cd-job", !!(copying() || d.copied));
    $$(".cd-st", ul).forEach((e) => { if (e._h !== h) { e._h = h; e.innerHTML = h; e.hidden = !h; } });
    $$(".cd-bar", ul).forEach((e) => { e.hidden = !copying(); e.firstChild.style.width = d.job.prog + "%"; });
    $$('[data-cd="play"]', ul).forEach((b) => { const k = pl ? "pause" : "play"; if (b._k !== k) { b._k = k; b.querySelector("svg, .ic").outerHTML = ic(k); const s = b.querySelector("span"); if (s) s.textContent = t(pl ? "Pause" : "Play"); b.setAttribute("aria-label", t(pl ? "Pause" : "Play")); } });
    $$('[data-cd="copy"]', ul).forEach((b) => { b.classList.toggle("cd-on", copying()); const s = b.querySelector("span"), x = t(copying() ? "Copying …" : "Copy CD"); if (s && s.textContent !== x) s.textContent = x; });
  }
  async function poll() {
    clearTimeout(tm);
    if (!libOpen || tab !== "cd") return;
    try {
      const n = await api("api/cd"); if (!libOpen || tab !== "cd") return;
      const same = d && ["state", "id", "artist", "album", "year", "cover", "found"].every((k) => d[k] === n[k]) && JSON.stringify(d.tracks) === JSON.stringify(n.tracks);
      const was = d && d.job.state; d = n; rev = n.rev;
      if (same) sync(); else draw($("#list"));
      if (was === "copy" && d.job.state === "done") { ALBUMS = null; toast(t("Copied: %s").replace("%s", d.job.saved)); }
    } catch (_) {}
    if (copying()) tm = setTimeout(poll, 1000);
  }
  function box(inner) {                              // a window over the page
    const b = document.createElement("div"); b.className = "cbox cd-box";
    b.innerHTML = `<div class="cbox-in" role="dialog" aria-modal="true">${inner}</div>`;
    const close = () => { try { oskHide(); } catch (_) {} b.classList.remove("on"); setTimeout(() => b.remove(), 200); };
    b.addEventListener("click", (e) => { if (e.target === b || e.target.closest("[data-x]")) close(); });
    b.addEventListener("focusin", (e) => { if (e.target.matches("input")) setTimeout(() => e.target.scrollIntoView({ block: "center" }), 60); });
    document.body.appendChild(b); requestAnimationFrame(() => b.classList.add("on"));
    return [b, close];
  }
  function askCopy() {
    let to = d.dest;
    const [b, close] = box(`<h3>${esc(t("Copy CD"))}</h3><p>${esc(t(d.copied ? "This CD is already in your library. Copy it once more?" : "Every song is saved as a FLAC file, exactly as it is on the CD."))}</p><div class="vr-lab">${esc(t("Save to"))}</div>
      <div class="vr-dests">${d.dests.map((x) => `<button class="vr-dest ${x.id === to ? "on" : ""}" data-dest="${esc(x.id)}">${ic(x.usb ? "usb" : "folder")}<span><b>${esc(x.usb ? t("USB drive") : t("Memory card"))}</b><small>${x.label ? esc(x.label) + " · " : ""}${gb(x.free)} ${esc(t("free"))}</small></span></button>`).join("")}</div>
      <p class="vr-note">${esc(t("Only for your own CDs and private use."))}</p><div class="cbox-b"><button class="pill" data-x>${esc(t("Cancel"))}</button><button class="pill solid" data-go>${ic("download")}${esc(t("Start copying"))}</button></div>`);
    b.addEventListener("click", async (e) => {
      const q = e.target.closest("[data-dest]"); if (q) { to = q.dataset.dest; $$(".vr-dest", b).forEach((x) => x.classList.toggle("on", x === q)); return; }
      if (e.target.closest("[data-go]")) { close(); try { d = await post("api/cd/copy", { dest: to }); sync(); poll(); } catch (er) { toast(t(er.message)); } }
    });
  }
  function names() {
    const [b, close] = box(`<h3>${esc(t("Change the names"))}</h3><div class="cd-form"><label>${esc(t("Artist"))}<input data-k="artist" value="${esc(d.artist)}" autocomplete="off"></label><label>${esc(t("Album"))}<input data-k="album" value="${esc(d.album)}" autocomplete="off"></label>
      <button class="pill" data-find>${ic("search")}${esc(t("Find the song names"))}</button></div>
      <div class="cd-tl">${d.tracks.map((x, i) => `<label><span>${x.n}</span><input data-ti="${i}" value="${esc(x.title)}" placeholder="${esc(t("Track %s").replace("%s", x.n))}" autocomplete="off"></label>`).join("")}</div>
      <div class="cbox-b"><button class="pill" data-x>${esc(t("Cancel"))}</button><button class="pill solid" data-go>${esc(t("Save"))}</button></div>`);
    const v = (k) => $(`[data-k="${k}"]`, b).value.trim();
    b.addEventListener("click", async (e) => {
      if (e.target.closest("[data-find]")) {
        if (!v("album")) return toast(t("Type in the album's name first."));
        try { d = await post("api/cd/find", { artist: v("artist"), album: v("album") }); close(); draw($("#list")); } catch (er) { toast(t(er.message)); }
      } else if (e.target.closest("[data-go]")) {
        try { d = await post("api/cd/edit", { artist: v("artist"), album: v("album"), tracks: $$("[data-ti]", b).map((x) => ({ title: x.value.trim() })) }); close(); draw($("#list")); } catch (er) { toast(t(er.message)); }
      }
    });
  }
  async function play(i) {
    try { await post("api/cd/play", { pos: i }); afterPlay(); } catch (e) { toast(t(e.message)); }
  }
  async function act(k) {
    if (k === "play") { if (cur() >= 0) { S.state = S.state === "play" ? "pause" : "play"; cmd("toggle"); return sync(); } return play(0); }
    if (k === "names") return names();
    if (k === "copy") {
      if (!copying()) return askCopy();
      if (await confirmBox(t("Stop copying? The songs copied so far are removed."), t("Stop"), true)) { try { d = await post("api/cd/stop"); sync(); } catch (e) { toast(t(e.message)); } }
      return;
    }
    if (k === "eject") {
      if (copying() && !await confirmBox(t("Stop copying? The songs copied so far are removed."), t("Eject"), true)) return;
      try { d = await post("api/cd/eject"); draw($("#list")); } catch (e) { toast(t(e.message)); }
    }
  }
  PLUG.push({
    key: "cd", title: "CD", icon: "cd", sub: "", rows: true, hidden: true,
    page: () => false,
    mine: (P) => P.source === "cd",
    async back() { if (libOpen) rootSave(true); tab = "cd"; view = null; $("#list").scrollTop = 0; if (libOpen) await renderList(true); else openLib(true); },
    async tile() { return null; },
    async click(e) {
      if (tab !== "cd" || !d) return false;
      const w = e.target.closest("[data-cdw]"); if (w) { toast(t("%s s of this song could not be read for certain (scratches).").replace("%s", w.dataset.cdw)); return true; }
      const b = e.target.closest("[data-cd]"), li = e.target.closest("[data-cdt]");
      if (b) { act(b.dataset.cd); return true; }
      if (li) { play(+li.dataset.cdt); return true; }
      return !!e.target.closest("li");
    },
    async render(ul, A) { d = await A("api/cd"); rev = d.rev; $("#crumb").classList.remove("on"); draw(ul); if (copying()) tm = setTimeout(poll, 1000); },
    leave(ul) { clearTimeout(tm); ul.classList.remove("cd-job"); },
    state() {                                        // every new state of the player
      const c = S.cd, h = document.documentElement, no = !c, was = h.classList.contains("NO-CD");
      if (was !== no) { h.classList.toggle("NO-CD", no); _ihDotsLast = null; try { ihDots(); } catch (_) {} }
      if (libOpen && tab === "cd") { if (c && c.rev !== rev) { rev = c.rev; poll(); } else sync(); }
      // a disc was put in while the home screen shows: its page opens by itself, like on a CD player
      const id = c && c.id || "";
      if (seen !== null && id && id !== seen && KIOSK && screen === "home" && !libOpen && !settingsOpen) { lastTouch = Date.now(); try { showSaver(false); } catch (_) {} openLib(true, "cd"); }
      seen = id;
    },
  });
  return { get: () => d };
})();
