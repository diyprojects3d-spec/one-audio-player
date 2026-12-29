"use strict";
/* record a record (server/vinyl.py) – the red button on the turntable's page and the page behind it. */
const VR = (() => {
  let el = null, d = null, tm = 0, busy = false, sig = "", dirty = 0;
  const clock = (s) => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = String(s % 60).padStart(2, "0"); return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`; };
  const gb = (b) => b > 1e10 ? Math.round(b / 1e9) + " GB" : (b / 1e9).toFixed(1) + " GB";
  const disc = `<svg class="vr-disc" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="48" fill="#17171a"/><g fill="none" stroke="#3a3a40" stroke-width=".7"><circle cx="50" cy="50" r="43"/><circle cx="50" cy="50" r="38"/><circle cx="50" cy="50" r="33"/><circle cx="50" cy="50" r="28"/><circle cx="50" cy="50" r="23"/></g><path d="M50 50 22 13A46 46 0 0 1 40 5z" fill="#fff" opacity=".07"/><path d="M50 50 78 87A46 46 0 0 1 60 95z" fill="#fff" opacity=".07"/><circle cx="50" cy="50" r="16" fill="#e8553b"/><circle cx="50" cy="50" r="2.4" fill="#0b0b0c"/></svg>`;
  const dests = () => `<div class="vr-lab">${esc(t("Save to"))}</div><div class="vr-dests">${d.dests.map((x) => `<button class="vr-dest ${x.id === d.dest ? "on" : ""}" data-dest="${esc(x.id)}">${ic(x.usb ? "usb" : "folder")}<span><b>${esc(x.usb ? t("USB drive") : t("Memory card"))}</b><small>${x.label ? esc(x.label) + " · " : ""}${gb(x.free)} ${esc(t("free"))}</small></span></button>`).join("")}</div>${d.dests.some((x) => x.usb) ? "" : `<p class="vr-note">${esc(t("Plug in a USB drive to save there."))}</p>`}`;

  const PAGES = {
    idle: () => [disc, `<h2>${esc(t("Record vinyl"))}</h2><p class="vr-txt">${esc(t("Start here, then lower the needle. It stops by itself 10 seconds after the music ends. Then you can add side B."))}</p>${dests()}
      <div class="vr-act"><button class="pill vr-red" data-a="start"><i></i>${esc(t("Start recording"))}</button></div><p class="vr-note">${esc(t("Only for your own records and private use."))}</p>`],
    rec: () => [disc.replace("vr-disc", "vr-disc turn"), `<div class="vr-live"><i></i>${esc(t(d.side > 1 ? "Recording – next side" : "Recording"))}</div><div class="vr-time" id="vr-time">${clock(d.t)}</div><div class="vr-lev"><i id="vr-lev"></i></div>
      <p class="vr-txt" id="vr-hint"></p><ol class="vr-songs" id="vr-songs"></ol><div class="vr-act"><button class="pill solid" data-a="stop">${esc(t("Stop and look at the songs"))}</button><button class="pill" data-a="cancel">${esc(t("Discard"))}</button></div>`],
    analyse: () => [disc, `<h2>${esc(t("Cutting into songs …"))}</h2><p class="vr-txt">${esc(t("This takes a moment."))}</p>`],
    save: () => [disc, `<h2>${esc(t("Saving …"))}</h2><div class="vr-lev big"><i id="vr-prog" style="width:${d.prog}%"></i></div><p class="vr-txt" id="vr-pc">${d.prog} %</p>`],
    done: () => [disc, `<h2>${ic("check")} ${esc(t("Saved"))}</h2><p class="vr-txt">${esc(d.saved)}</p><div class="vr-act"><button class="pill solid" data-a="open">${esc(t("Open the album"))}</button><button class="pill" data-a="reopen">${esc(t("Change the songs"))}</button><button class="pill" data-a="again">${esc(t("Record another one"))}</button></div>`],
  };
  function review() {
    const on = d.tracks.filter((x) => x.on);
    return `<div class="vr-form"><label>${esc(t("Artist"))}<input id="vr-artist" value="${esc(d.artist)}" autocomplete="off"></label><label>${esc(t("Album"))}<input id="vr-album" value="${esc(d.album)}" autocomplete="off"></label>
      <button class="pill" data-a="find">${ic("search")}${esc(t("Find the song names"))}</button>
      <p class="vr-note" id="vr-fnote">${esc(t(d.found === "list" ? "Song names and lengths found." : d.found === "none" ? "Album not found – check the names, or type the songs in." : "Type in artist and album, then the song names can be looked up."))}</p>
      ${dests()}<div class="vr-act"><button class="pill" data-a="more"><i class="vr-dot"></i>${esc(t("Add side B"))}</button></div><div class="vr-act"><button class="pill solid" data-a="save">${esc(t("Save"))} · ${on.length}</button><button class="pill" data-a="cancel">${esc(t("Discard"))}</button></div></div>
      <div class="vr-list">${d.tracks.map((x, i) => `<div class="vr-tr ${x.on ? "" : "off"}"><button class="vr-ck" data-on="${i}" aria-label="${esc(t("Save this song"))}">${x.on ? ic("check") : ""}</button><span class="vr-n">${i + 1}</span><input data-ti="${i}" value="${esc(x.title)}" placeholder="${esc(t("Song"))} ${i + 1}" autocomplete="off"><span class="vr-l">${clock(x.e - x.s)}</span>${i + 1 < d.tracks.length ? `<button class="vr-join" data-join="${i}" title="${esc(t("Join with the next one"))}" aria-label="${esc(t("Join with the next one"))}">${ic("link")}</button>` : '<span class="vr-join"></span>'}</div>`).join("")}</div>`;
  }
  function draw() {
    if (!el || !d) return;
    const k = [d.state, d.error, d.dest, d.dests.map((x) => x.id).join(), d.state === "review" ? dirty : 0].join("|");
    if (k !== sig) {
      sig = k;
      const sc = $(".vr-list", el), top = sc ? sc.scrollTop : 0;
      const b = $(".vr-b", el), rv = d.state === "review";
      b.className = "vr-b " + (rv ? "rv" : "two");
      const p = rv ? null : (PAGES[d.state] || PAGES.idle)();
      b.innerHTML = rv ? review() : `<div class="vr-pic">${p[0]}</div><div class="vr-main">${p[1]}</div>`;
      if (d.error) { const e = document.createElement("p"); e.className = "vr-err"; e.textContent = t(d.error); (rv ? $(".vr-form", b) : $(".vr-main", b)).prepend(e); }
      if (rv && $(".vr-list", b)) $(".vr-list", b).scrollTop = top;
      $(".vr-h b", el).textContent = t(rv ? "Your recording" : "Turntable");
    }
    if (d.state === "rec") {
      $("#vr-time", el).textContent = clock(d.t);
      $("#vr-lev", el).style.width = Math.min(100, Math.max(0, (20 * Math.log10(Math.max(d.level, 1e-4)) + 50) * 2)) + "%";
      $("#vr-hint", el).textContent = t(!d.running ? "Paused – press play to go on." : d.quiet > 3 ? "Quiet – if no music follows, the recording ends by itself." : "Let the record play. You can leave this page.");
      const sg = $("#vr-songs", el), h = d.songs.map((x) => `<li><b>${esc(x.title)}</b> <span>${esc(x.artist)}</span></li>`).slice(-4).join("");
      if (sg._h !== h) { sg._h = h; sg.innerHTML = h; }
    }
    if (d.state === "save") { $("#vr-prog", el).style.width = d.prog + "%"; $("#vr-pc", el).textContent = d.prog + " %"; }
  }
  async function poll() {
    clearTimeout(tm);
    if (!el) return;
    if (!busy) { try { const n = await api("api/vinyl"); if (el && !busy && !(d && d.state === "review" && n.state === "review" && (n.rev === d.rev || el.contains(document.activeElement) && document.activeElement.matches("input")))) { if (d && d.rev !== n.rev) dirty++; d = n; draw(); } } catch (_) {} }
    if (el) tm = setTimeout(poll, d && d.state === "rec" ? 500 : 1000);
  }
  const collect = () => { if (!d || d.state !== "review" || !$("#vr-artist", el)) return; d.artist = $("#vr-artist", el).value.trim(); d.album = $("#vr-album", el).value.trim(); $$("[data-ti]", el).forEach((i) => { d.tracks[+i.dataset.ti].title = i.value.trim(); }); };
  const body = () => ({ artist: d.artist, album: d.album, tracks: d.tracks, dest: d.dest });
  async function act(p, b) {
    if (busy) return;
    busy = true;
    try { d = await post("api/vinyl/" + p, b); dirty++; draw(); } catch (e) { toast(t(e.message)); } finally { busy = false; }
  }
  async function click(e) {
    const b = e.target.closest("button"); if (!b) return;
    const a = b.dataset.a;
    if (a === "close") return close();
    if (b.dataset.dest) { collect(); d.dest = b.dataset.dest; if (d.state === "review") { act("edit", body()); } return draw(); }
    if (b.dataset.on !== undefined) { collect(); const x = d.tracks[+b.dataset.on]; x.on = !x.on; dirty++; draw(); return act("edit", body()); }
    if (b.dataset.join !== undefined) {
      collect(); const i = +b.dataset.join, x = d.tracks[i], y = d.tracks[i + 1];
      x.e = y.e; x.title = x.title || y.title; d.tracks.splice(i + 1, 1); d.tracks.forEach((q, k) => { q.n = k + 1; }); dirty++; draw(); return act("edit", body());
    }
    if (a === "start") return act("start", { dest: d.dest });
    if (a === "stop") return act("stop");
    if (a === "more") { collect(); await act("edit", body()); return act("more"); }
    if (a === "find") { collect(); if (!d.album) return toast(t("Type in the album's name first.")); return act("find", { artist: d.artist, album: d.album.replace(/\s*\(vinyl\)/i, "") }); }
    if (a === "save") { collect(); return act("save", body()); }
    if (a === "cancel") { if (await confirmBox(t("Throw this recording away?"), t("Discard"), true)) { await act("discard"); } return; }
    if (a === "reopen") return act("reopen");
    if (a === "again") return act("discard");
    if (a === "open") {
      const name = d.saved, b0 = b; b0.disabled = true;
      for (let i = 0; i < 15 && el; i++) {                       // the library needs a moment to read the new files
        try { ALBUMS = await api("api/albums"); } catch (_) {}
        const x = (Array.isArray(ALBUMS) ? ALBUMS : []).find((q) => q.album === name);
        if (x) {
          close();
          tab = "albums"; $$("#tabs button").forEach((q) => q.classList.toggle("on", q.dataset.tab === "albums"));
          view = { type: "album", a: x, parent: null }; $("#list").scrollTop = 0; albFrom = {}; return openLib(true);
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
      b0.disabled = false;
    }
  }
  function close() { if (!el) return; collect(); if (d && d.state === "review") post("api/vinyl/edit", body()).catch(() => {}); try { oskHide(); } catch (_) {} const x = el; el = null; clearTimeout(tm); x.classList.remove("on"); setTimeout(() => x.remove(), 200); }
  async function open() {
    if (el) return;
    try { d = await api("api/vinyl"); } catch (e) { return toast(e.message); }
    sig = ""; el = document.createElement("div"); el.className = "vr"; el.setAttribute("role", "dialog");
    el.innerHTML = `<div class="vr-h"><b></b><button class="icon" data-a="close" aria-label="${esc(t("Close"))}">${ic("back")}</button></div><div class="vr-b"></div>`;
    el.addEventListener("click", click);
    el.addEventListener("focusin", (e) => { if (e.target.matches("input")) setTimeout(() => e.target.scrollIntoView({ block: "center" }), 60); });   // above the on-screen keyboard
    document.body.appendChild(el); draw(); requestAnimationFrame(() => el && el.classList.add("on")); tm = setTimeout(poll, 500);
  }
  /* the button on the player's page */
  const btn = $("#b-rec"); btn.onclick = (e) => { e.stopPropagation(); open(); };
  let last = null, at = 0, vt = 0;
  function paint() {
    const v = S && S.vrec, show = S && (S.source === "phono" || (v && v.state !== "done"));
    btn.hidden = !show; if (!show) return;
    if (v && (v.t !== vt || !last || last !== v.state)) { vt = v.t; at = Date.now(); last = v.state; }
    btn.classList.toggle("on", !!v && v.state === "rec");
    const h = v && v.state === "rec" ? clock(v.t + (S.source === "phono" && S.state === "play" ? Math.min(6, (Date.now() - at) / 1000) : 0)) : t(!v || v.state === "done" ? "Record" : v.state === "review" ? "Recording ready" : v.state === "save" ? "Saving …" : "Cutting into songs …");
    if (btn._h !== h) { btn._h = h; btn.innerHTML = "<i></i>" + esc(h); }
  }
  setInterval(paint, 1000);
  return { open, close, paint };
})();
