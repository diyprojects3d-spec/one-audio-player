/* One Audio Player language engine.
   The app is written in English. A language file (i18n/<code>.js) maps those English texts to another language;
   every text that appears on the screen, and every placeholder / label / title, is translated as it appears.
   Texts that are not in a dictionary simply stay English. To add a language: copy i18n/hu.js, translate the right-hand sides. */
(function () {
  const I = (window.I18N = { lang: "en", loc: "en-GB", langs: [["en", "English"]], dict: {}, pats: [], files: {}, cache: new Map() });
  const ATTRS = ["placeholder", "aria-label", "title", "alt"];
  const srcT = new WeakMap(), srcA = new WeakMap();
  const SKIP = /^(SCRIPT|STYLE|TEXTAREA)$/;

  I.add = (code, def) => {
    I.files[code] = def;
    if (!I.langs.some((l) => l[0] === code)) I.langs.push([code, def.name]);
  };
  // the languages the player knows, in the order shown (files are loaded when one is chosen)
  I.known = [["en", "English"], ["hu", "Magyar"], ["de", "Deutsch"], ["fr", "Français"], ["es", "Español"], ["it", "Italiano"], ["pt", "Português"],
    ["nl", "Nederlands"], ["pl", "Polski"], ["cs", "Čeština"], ["sk", "Slovenčina"], ["ro", "Română"], ["hr", "Hrvatski"], ["sr", "Srpski"],
    ["sv", "Svenska"], ["da", "Dansk"], ["nb", "Norsk"], ["fi", "Suomi"], ["tr", "Türkçe"], ["ru", "Русский"], ["uk", "Українська"], ["zh", "中文"], ["ja", "日本語"]];

  function tr(s) {
    if (I.lang === "en" || !/[A-Za-zÀ-ž]{2}/.test(s)) return s;
    let r = I.cache.get(s);
    if (r !== undefined) return r;
    r = I.dict[s];
    if (r === undefined) {
      r = s;
      for (const [re, to] of I.pats) { if (re.test(s)) { r = s.replace(re, to); break; } }
    }
    if (I.cache.size > 4000) I.cache.clear();
    I.cache.set(s, r);
    return r;
  }
  window.t = (s) => tr(s);          // for texts that are not shown through the page (e.g. a confirm box)

  function textNode(n) {
    const cur = n.nodeValue, o = srcT.get(n);
    if (o && cur === o.out) { const out = lead(o.src) + tr(o.src.trim()) + trail(o.src); if (out !== cur) { n.nodeValue = out; o.out = out; } return; }
    const core = cur.trim();
    if (!core) return;
    const out = lead(cur) + tr(core) + trail(cur);
    srcT.set(n, { src: cur, out });
    if (out !== cur) n.nodeValue = out;
  }
  const lead = (s) => s.match(/^\s*/)[0], trail = (s) => s.match(/\s*$/)[0];
  function attrs(el) {
    if (!el.getAttribute) return;
    let m = srcA.get(el);
    for (const a of ATTRS) {
      const cur = el.getAttribute(a);
      if (cur == null) continue;
      const o = m && m[a];
      if (o && cur === o.out) { const out = tr(o.src); if (out !== cur) { el.setAttribute(a, out); o.out = out; } continue; }
      const out = tr(cur);
      if (!m) srcA.set(el, (m = {}));
      m[a] = { src: cur, out };
      if (out !== cur) el.setAttribute(a, out);
    }
  }
  function walk(root) {
    if (root.nodeType === 3) return root.parentNode && !SKIP.test(root.parentNode.nodeName) && textNode(root);
    if (root.nodeType !== 1 || SKIP.test(root.nodeName)) return;
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) { if (!SKIP.test(n.parentNode.nodeName)) textNode(n); }
      else if (!SKIP.test(n.nodeName)) attrs(n);
    }
  }
  let busy = false;
  const mo = new MutationObserver((list) => {
    if (busy) return;
    busy = true;
    try {
      for (const m of list) {
        if (m.type === "characterData") textNode(m.target);
        else if (m.type === "attributes") attrs(m.target);
        else m.addedNodes.forEach(walk);
      }
    } finally { busy = false; mo.takeRecords(); }
  });
  function start() { mo.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS }); walk(document.body); }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);

  I.apply = () => { busy = true; try { I.cache.clear(); walk(document.body); } finally { busy = false; mo.takeRecords(); } };

  // choose a language: load its file if needed, then translate everything on the screen
  I.set = (code) => new Promise((resolve) => {
    code = I.known.some((l) => l[0] === code) ? code : "en";
    const done = () => {
      const f = I.files[code];
      I.lang = f ? code : "en";
      I.dict = f ? f.dict : {};
      I.pats = f ? (f.pats || []).map(([re, to]) => [new RegExp(re), to]) : [];
      I.loc = f && f.locale ? f.locale : "en-GB";
      document.documentElement.lang = I.lang;
      I.apply();
      document.dispatchEvent(new Event("languagechange-oneos"));
      resolve(I.lang);
    };
    if (code === "en" || I.files[code]) return done();
    const s = document.createElement("script");
    s.src = "i18n/" + code + ".js";
    s.onload = done; s.onerror = () => { code = "en"; done(); };
    document.head.appendChild(s);
  });

  // best guess from the browser (used by the first-start wizard)
  I.guess = () => {
    const l = (navigator.language || "en").toLowerCase();
    return I.known.map((k) => k[0]).find((c) => l.startsWith(c)) || (l.startsWith("no") || l.startsWith("nn") ? "nb" : l.startsWith("bs") ? "hr" : "en");
  };
})();
