"use strict";
/* Line icons (24×24, stroke) and realistic weather icons. */
const IC = {
  prev: '<path d="M6 5v14"/><path d="M19 6.5v11a.8.8 0 0 1-1.2.7L9.5 12.7a.8.8 0 0 1 0-1.4l8.3-5.5a.8.8 0 0 1 1.2.7z"/>',
  next: '<path d="M18 5v14"/><path d="M5 6.5v11a.8.8 0 0 0 1.2.7l8.3-5.5a.8.8 0 0 0 0-1.4L6.2 5.8A.8.8 0 0 0 5 6.5z"/>',
  play: '<path d="M8 5.5v13a.8.8 0 0 0 1.2.7l10.3-6.5a.8.8 0 0 0 0-1.4L9.2 4.8A.8.8 0 0 0 8 5.5z" fill="currentColor"/>',
  pause: '<rect x="6.5" y="5" width="3.6" height="14" rx="1" fill="currentColor" stroke="none"/><rect x="13.9" y="5" width="3.6" height="14" rx="1" fill="currentColor" stroke="none"/>',
  vol: '<path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a7.8 7.8 0 0 1 0 11"/>',
  mute: '<path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>',
  home: '<path d="M4 11.2 12 4.5l8 6.7"/><path d="M6.3 9.5V19.5h4.2v-5.3h3v5.3h4.2V9.5"/>',
  grid: '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
  image: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="M3.5 17l5-5 4 4 3-3 5 5"/>',
  flame: '<path d="M12 3c.6 3.2 4.8 5.6 4.8 10.2A4.8 4.8 0 0 1 12 18a4.8 4.8 0 0 1-4.8-4.8c0-2.6 1.6-3.9 2.3-5.6.6 1.6 1.4 2.4 2.3 2.8C12.6 8.5 12.2 5.6 12 3z"/><path d="M12 21c-1.4 0-2.4-1-2.4-2.3 0-1.4 1.3-2 2.4-3.6 1.1 1.6 2.4 2.2 2.4 3.6 0 1.3-1 2.3-2.4 2.3z"/>',
  standby: '<path d="M19 14.5A7.5 7.5 0 1 1 9.5 5a6 6 0 0 0 9.5 9.5z"/>',
  vinyl: '<circle cx="11" cy="12" r="8.5"/><circle cx="11" cy="12" r="2.2"/><path d="M11 6.2a5.8 5.8 0 0 1 5.6 4.3"/><path d="M19.5 3.5v6.8l-3 3.2"/>',
  cd: '<circle cx="12" cy="12" r="8.8"/><circle cx="12" cy="12" r="2.6"/><path d="M12 6a6 6 0 0 1 6 6M12 18a6 6 0 0 1-6-6"/>',
  edit: '<path d="M5 19l1-4L16.5 4.5a1.8 1.8 0 0 1 2.6 0l.4.4a1.8 1.8 0 0 1 0 2.6L9 18z"/><path d="M14.5 6.5l3 3"/>',
  tuck: '<path d="M6 15l6-6 6 6"/><path d="M7 4.5h10"/>',
  eject: '<path d="M5.5 14.5 12 6.5l6.5 8zM5.5 18.5h13"/>',
  aux: '<path d="M4 12h7"/><rect x="11" y="9.5" width="5" height="5" rx="1"/><path d="M16 12h4"/><path d="M20 10v4"/><circle cx="4" cy="12" r="1.2"/>',
  knob: '<circle cx="12" cy="12" r="8"/><path d="M12 4v5"/><path d="M4.5 19.5l1.5-1.5M19.5 19.5L18 18"/>',
  list: '<path d="M4 6h16M4 12h16M4 18h10"/>',
  mic: '<rect x="9" y="2.5" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  queue: '<path d="M4 6h11M4 11h11M4 16h7"/><path d="M16 14v7l5-3.5z"/>',
  gear: '<path d="M18.69 9.93 L21.02 10.17 L21.02 13.83 L18.69 14.07 L18.19 15.27 L19.67 17.08 L17.08 19.67 L15.27 18.19 L14.07 18.69 L13.83 21.02 L10.17 21.02 L9.93 18.69 L8.73 18.19 L6.92 19.67 L4.33 17.08 L5.81 15.27 L5.31 14.07 L2.98 13.83 L2.98 10.17 L5.31 9.93 L5.81 8.73 L4.33 6.92 L6.92 4.33 L8.73 5.81 L9.93 5.31 L10.17 2.98 L13.83 2.98 L14.07 5.31 L15.27 5.81 L17.08 4.33 L19.67 6.92 L18.19 8.73Z" stroke-linejoin="round"/><circle cx="12" cy="12" r="3"/>',
  lan: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><rect x="8" y="3" width="8" height="6" rx="1"/><path d="M12 9v4M4 21v-4h16v4M12 13v8"/><rect x="2" y="17" width="4" height="4" rx=".6"/><rect x="10" y="17" width="4" height="4" rx=".6"/><rect x="18" y="17" width="4" height="4" rx=".6"/></g>',
  eye: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></g>',
  wifi: '<g fill="currentColor" stroke="currentColor" stroke-width="1" stroke-linejoin="round"><path d="M12 20.2L8.96 17.16A4.3 4.3 0 0 1 15.04 17.16Z"/><path d="M5.21 13.41A9.6 9.6 0 0 1 18.79 13.41L16.88 15.32A6.9 6.9 0 0 0 7.12 15.32Z"/><path d="M1.53 9.73A14.8 14.8 0 0 1 22.47 9.73L20.56 11.64A12.1 12.1 0 0 0 3.44 11.64Z"/></g>',
  lock: '<rect x="5.5" y="11" width="13" height="9" rx="1.5"/><path d="M8.5 11V8a3.5 3.5 0 0 1 7 0v3"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  note: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
  radio: '<circle cx="12" cy="12" r="2"/><path d="M8.2 15.8a5.4 5.4 0 0 1 0-7.6M15.8 8.2a5.4 5.4 0 0 1 0 7.6M5.4 18.6a9.3 9.3 0 0 1 0-13.2M18.6 5.4a9.3 9.3 0 0 1 0 13.2"/>',
  airplay: '<rect x="4" y="3" width="9" height="18" rx="2"/><path d="M8 18h1"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11"/>',
  tidal: '<path d="M9 18V6l9-2v11"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="15.5" cy="15" r="2.5"/><path d="M19.5 3.5c1 1 1.5 2.2 1.5 3.5M21.8 1.8"/>',
  eq: '<path d="M6 4v16M12 4v16M18 4v16"/><rect x="4.2" y="11.5" width="3.6" height="5" rx="1.8" fill="currentColor"/><rect x="10.2" y="5.5" width="3.6" height="5" rx="1.8" fill="currentColor"/><rect x="16.2" y="9" width="3.6" height="5" rx="1.8" fill="currentColor"/>',
  tone: '<circle cx="12" cy="12" r="6.2"/><path d="M12 12L14.6 8.6"/><path d="M5.49 18.51L4.36 19.64"/><path d="M2.80 12.00L1.20 12.00"/><path d="M5.49 5.49L4.36 4.36"/><path d="M12.00 2.80L12.00 1.20"/><path d="M18.51 5.49L19.64 4.36"/><path d="M21.20 12.00L22.80 12.00"/><path d="M18.51 18.51L19.64 19.64"/>',
  bt: '<path d="M7 7l10 10-5 4V3l5 4L7 17"/>',
  back: '<path d="M15 18l-6-6 6-6"/>',
  music: '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
  download: '<path d="M12 4v11m-4.5-4.5L12 15l4.5-4.5M5 19h14"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  del: '<path d="M9 6h11v12H9l-6-6z"/><path d="M12.5 9.5l5 5M17.5 9.5l-5 5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.6.5 1.1 1.3 1.1 2.2h5c0-.9.5-1.7 1.1-2.2A6 6 0 0 0 12 3z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.4 9.6a2.7 2.7 0 1 1 3.9 2.4c-.9.5-1.3 1-1.3 2M12 16.6v.4"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
  folder: '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/>',
  refresh: '<path d="M19.5 12a7.5 7.5 0 1 0-2.2 5.3"/><path d="M19.5 6.2v5.8h-5.8"/>',   // centred on the same line as the other icons
  dac: '<rect x="3" y="6" width="18" height="12" rx="1.5"/><circle cx="8" cy="12" r="2.2"/><path d="M13 10h5M13 14h5"/>',
  screen: '<rect x="2.5" y="6" width="19" height="10" rx="1.5"/><path d="M9 20h6M12 16v4"/>',
  plug: '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  usb: '<path d="M12 3v14"/><path d="M9 6l3-3 3 3"/><circle cx="12" cy="19" r="2"/><path d="M12 13l-4-3V8M12 11l4-2V7"/>',
  power: '<path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"/>',
  up: '<path d="M6 15l6-6 6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  repeat: '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H20M17 3l3 3-3 3M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H4M7 21l-3-3 3-3"/>',
  shuffle: '<path d="M3 7h3.5c4 0 6 10 10 10H21M3 17h3.5c1.6 0 2.8-1.6 3.8-3.6M13.7 9.6C14.7 8 15.6 7 16.5 7H21M18 4l3 3-3 3M18 14l3 3-3 3"/>',
  update: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 19h16"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  text: '<path d="M4 7V5h16v2M12 5v14M9 19h6"/>',
  rotate: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
};
function ic(name, cls = "") {
  return `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[name] || ""}</svg>`;
}

/* ---------- weather icons (gradients, gentle motion) ---------- */
const WDEFS = `
<radialGradient id="g-sun" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#fff6c2"/><stop offset=".45" stop-color="#ffc93c"/><stop offset="1" stop-color="#ff8a00"/></radialGradient>
<radialGradient id="g-glow"><stop offset="0" stop-color="#ffb53d" stop-opacity=".45"/><stop offset="1" stop-color="#ff8a00" stop-opacity="0"/></radialGradient>
<linearGradient id="g-ray" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd25a"/><stop offset="1" stop-color="#ff9a1f"/></linearGradient>
<linearGradient id="g-cloud" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#c3ccd8"/></linearGradient>
<linearGradient id="g-cloud-dark" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b8c1cc"/><stop offset="1" stop-color="#6f7a88"/></linearGradient>
<linearGradient id="g-cloud-storm" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8d96a3"/><stop offset="1" stop-color="#3f4652"/></linearGradient>
<radialGradient id="g-cloud-hl" cx="40%" cy="20%" r="60%"><stop offset="0" stop-color="#fff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
<linearGradient id="g-ca" gradientUnits="userSpaceOnUse" x1="0" y1="22" x2="0" y2="52"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#d9e2ee"/></linearGradient>
<linearGradient id="g-ca-d" gradientUnits="userSpaceOnUse" x1="0" y1="22" x2="0" y2="52"><stop offset="0" stop-color="#c9d1dc"/><stop offset="1" stop-color="#8e99a8"/></linearGradient>
<linearGradient id="g-ca-s" gradientUnits="userSpaceOnUse" x1="0" y1="22" x2="0" y2="52"><stop offset="0" stop-color="#9aa3b0"/><stop offset="1" stop-color="#555e6c"/></linearGradient>
<linearGradient id="g-drop2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a8dcff"/><stop offset="1" stop-color="#2f86f0"/></linearGradient>
<linearGradient id="g-drop" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fd6ff"/><stop offset="1" stop-color="#2f80ed"/></linearGradient>
<linearGradient id="g-bolt" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff07a"/><stop offset="1" stop-color="#ffa000"/></linearGradient>
<linearGradient id="g-moon" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fffbe9"/><stop offset="1" stop-color="#c9c2ae"/></linearGradient>
<mask id="m-moon" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64"><rect width="64" height="64" fill="#fff"/><circle cx="40" cy="25" r="14" fill="#000"/></mask>
<mask id="m-moon2" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64"><rect width="64" height="64" fill="#fff"/><circle cx="31" cy="16" r="9" fill="#000"/></mask>
<radialGradient id="g-moonglow"><stop offset="0" stop-color="#fff4d0" stop-opacity=".25"/><stop offset="1" stop-color="#fff4d0" stop-opacity="0"/></radialGradient>
<radialGradient id="g-sun2" cx="38%" cy="32%" r="75%"><stop offset="0" stop-color="#fffde6"/><stop offset=".35" stop-color="#ffec80"/><stop offset=".78" stop-color="#ffc21f"/><stop offset="1" stop-color="#f29a00"/></radialGradient>
<radialGradient id="g-halo"><stop offset=".55" stop-color="#ffd24a" stop-opacity=".9"/><stop offset="1" stop-color="#ffc21f" stop-opacity="0"/></radialGradient>
<radialGradient id="g-glow2"><stop offset="0" stop-color="#ffd34f" stop-opacity=".55"/><stop offset="1" stop-color="#ffb000" stop-opacity="0"/></radialGradient>
<linearGradient id="g-raytip" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#ffe064"/><stop offset="1" stop-color="#ffb81f"/></linearGradient>
<radialGradient id="g-puff" cx="38%" cy="28%" r="78%"><stop offset="0" stop-color="#fff"/><stop offset=".6" stop-color="#f6f9fc"/><stop offset="1" stop-color="#d6dfea"/></radialGradient>
<radialGradient id="g-puff-d" cx="38%" cy="28%" r="78%"><stop offset="0" stop-color="#e3e8ee"/><stop offset=".6" stop-color="#b7c0cc"/><stop offset="1" stop-color="#8b96a5"/></radialGradient>
<radialGradient id="g-puff-s" cx="38%" cy="28%" r="78%"><stop offset="0" stop-color="#aab3c0"/><stop offset=".6" stop-color="#737d8c"/><stop offset="1" stop-color="#4a5260"/></radialGradient>
<linearGradient id="g-shade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7f93ad" stop-opacity="0"/><stop offset="1" stop-color="#7f93ad" stop-opacity=".55"/></linearGradient>
<linearGradient id="g-shade-s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1e2430" stop-opacity="0"/><stop offset="1" stop-color="#1e2430" stop-opacity=".5"/></linearGradient>
<clipPath id="cl-cloud"><circle cx="15" cy="43" r="8"/><circle cx="25" cy="45" r="9"/><circle cx="37" cy="45" r="9"/><circle cx="48" cy="43" r="8"/><circle cx="22" cy="36" r="10"/><circle cx="34" cy="34" r="12"/><circle cx="45" cy="37" r="9"/><circle cx="30" cy="27" r="9"/></clipPath>`;
const PUFFS = [[15, 43, 8], [48, 43, 8], [25, 45, 9], [37, 45, 9], [22, 36, 10], [45, 37, 9], [34, 34, 12], [30, 27, 9]];
const cloud = (kind = "w", t = "") => {          // smooth iPhone-style cloud: one soft shape, light top, slightly darker belly
  const f = kind === "s" ? "url(#g-ca-s)" : kind === "d" ? "url(#g-ca-d)" : "url(#g-ca)";
  return `<g ${t}><g class="drift" fill="${f}"><circle cx="22" cy="40" r="9"/><circle cx="33" cy="34" r="12"/><circle cx="44" cy="40" r="9"/><rect x="13" y="40" width="40" height="12" rx="6"/></g></g>`;
};
const sunCore = (cx, cy, r) =>
  `<circle cx="${cx}" cy="${cy}" r="${r * 2.3}" fill="url(#g-glow2)"/>
   <g class="rays" style="transform-origin:${cx}px ${cy}px">${Array.from({ length: 24 }, (_, i) => { const long = i % 2 === 0, L = r * (long ? 1.78 : 1.5), w = long ? 1.7 : 1.2;
    return `<polygon points="${cx + r * 1.05},${cy - w} ${cx + L},${cy} ${cx + r * 1.05},${cy + w}" fill="url(#g-raytip)" transform="rotate(${i * 15} ${cx} ${cy})"/>`; }).join("")}</g>
   <circle cx="${cx}" cy="${cy}" r="${r * 1.16}" fill="url(#g-halo)"/>
   <circle cx="${cx}" cy="${cy}" r="${r}" fill="url(#g-sun2)"/>
   <ellipse cx="${cx - r * .32}" cy="${cy - r * .5}" rx="${r * .5}" ry="${r * .27}" fill="#fff" opacity=".55" transform="rotate(-30 ${cx - r * .32} ${cy - r * .5})"/>`;
const rain = (n = 3, sz = 1) => Array.from({ length: n }, (_, i) => {   // teardrop-shaped drops
  const x = n === 2 ? 26 + i * 12 : 21 + i * (22 / Math.max(1, n - 1)), y = 49 + (i % 2) * 4;
  return `<g class="fall" style="animation-delay:${i * .28}s"><path transform="translate(${x} ${y}) rotate(12) scale(${sz})" d="M0 -4.2C1.5 -1.6 2.7 .1 2.7 1.6A2.7 2.7 0 0 1 -2.7 1.6C-2.7 .1 -1.5 -1.6 0 -4.2Z" fill="url(#g-drop2)"/></g>`; }).join("");
const flakes = [20, 30, 40].map((x, i) => `<circle class="fall" style="animation-delay:${i * .5}s" cx="${x + 2}" cy="52" r="2.4" fill="#fff"/>`).join("");
const W_SVG = {
  sun: `<svg viewBox="0 0 64 64">${sunCore(32, 32, 12)}</svg>`,
  moon: `<svg viewBox="0 0 64 64"><circle cx="30" cy="34" r="26" fill="url(#g-moonglow)"/><circle cx="30" cy="34" r="17" fill="url(#g-moon)" mask="url(#m-moon)"/></svg>`,
  partly: `<svg viewBox="0 0 64 64">${sunCore(24, 22, 11)}${cloud("w", 'transform="translate(7 6) scale(.86)"')}</svg>`,
  partlyNight: `<svg viewBox="0 0 64 64"><circle cx="24" cy="22" r="11" fill="url(#g-moon)" mask="url(#m-moon2)"/>${cloud("w", 'transform="translate(7 6) scale(.86)"')}</svg>`,
  cloud: `<svg viewBox="0 0 64 64">${cloud("d", 'transform="translate(14 -4) scale(.72)"')}${cloud("w", 'transform="translate(0 4) scale(.92)"')}</svg>`,
  fog: `<svg viewBox="0 0 64 64">${cloud("w", 'transform="translate(2 -6) scale(.9)"')}<rect x="12" y="46" width="40" height="3.5" rx="1.75" fill="#dfe5ec" opacity=".9"/><rect x="18" y="53" width="30" height="3.5" rx="1.75" fill="#dfe5ec" opacity=".65"/></svg>`,
  drizzle: `<svg viewBox="0 0 64 64">${rain(2, .85)}${cloud("w", 'transform="translate(2 -8) scale(.92)"')}</svg>`,
  rain: `<svg viewBox="0 0 64 64">${rain(3, 1.05)}${cloud("d", 'transform="translate(2 -8) scale(.92)"')}</svg>`,
  snow: `<svg viewBox="0 0 64 64">${flakes}${cloud("w", 'transform="translate(2 -8) scale(.92)"')}</svg>`,
  storm: `<svg viewBox="0 0 64 64"><path class="flash" d="M34 38l-8 12h7l-4 11 12-15h-7l4-8z" fill="url(#g-bolt)"/>${cloud("s", 'transform="translate(2 -8) scale(.92)"')}</svg>`,
};
function wInfo(code, day = true) {
  const c = Number(code);
  if (c === 0) return [day ? "sun" : "moon", "Clear"];
  if (c === 1) return [day ? "partly" : "partlyNight", "Mostly clear"];
  if (c === 2) return [day ? "partly" : "partlyNight", "Partly cloudy"];
  if (c === 3) return ["cloud", "Overcast"];
  if (c === 45 || c === 48) return ["fog", "Fog"];
  if (c >= 51 && c <= 57) return ["drizzle", c >= 56 ? "Freezing drizzle" : "Drizzle"];
  if (c >= 61 && c <= 67) return ["rain", c === 61 ? "Light rain" : c === 65 ? "Heavy rain" : c >= 66 ? "Freezing rain" : "Rain"];
  if (c >= 71 && c <= 77) return ["snow", c === 71 ? "Light snow" : c === 75 ? "Heavy snow" : "Snow"];
  if (c >= 80 && c <= 82) return ["rain", "Showers"];
  if (c === 85 || c === 86) return ["snow", "Snow showers"];
  if (c >= 95) return ["storm", c === 95 ? "Thunderstorm" : "Thunderstorm with hail"];
  return ["cloud", ""];
}

/* Moon icon that shows the real phase of today (mean lunar cycle, good to about half a day). */
function moonPhase(d = new Date()) {
  const syn = 29.530588853, age = (((d.getTime() - Date.UTC(2000, 0, 6, 18, 14)) / 86400000) % syn + syn) % syn;
  return age / syn;                    // 0 new, .25 first quarter, .5 full, .75 last quarter
}
function moonSvg(cloudy, lat) {
  const p = moonPhase(), k = Math.cos(p * 6.2832), R = cloudy ? 11 : 24, cx = cloudy ? 24 : 32, cy = cloudy ? 22 : 32;
  const waxing = p < .5, flip = (waxing ? 0 : 1) ^ (lat != null && lat < 0 ? 1 : 0), south = lat != null && lat < 0;
  const shade = (kk) => {                                   // the unlit part: whole disc minus the lit part (evenodd)
    const rx = Math.max(.01, Math.abs(kk) * R);
    return `M0 ${-R}A${R} ${R} 0 1 1 0 ${R}A${R} ${R} 0 1 1 0 ${-R}zM0 ${-R}A${R} ${R} 0 0 1 0 ${R}A${rx} ${R} 0 0 ${kk > 0 ? 0 : 1} 0 ${-R}z`;
  };
  const full = Math.abs(p - .5) < .012, none = p < .012 || p > .988;
  const sh = full ? "" : [-.07, 0, .07].map((d) => `<path d="${none ? `M0 ${-R}A${R} ${R} 0 1 1 0 ${R}A${R} ${R} 0 1 1 0 ${-R}z` : shade(Math.max(-1, Math.min(1, k + d)))}" fill="#050918" fill-opacity=".5" fill-rule="evenodd"/>`).join("");
  return `<svg viewBox="0 0 64 64"><circle cx="${cx}" cy="${cy}" r="${R * 1.5}" fill="url(#g-moonglow)"/>`
    + `<g transform="translate(${cx} ${cy})"><image href="moon.png" x="${-R}" y="${-R}" width="${R * 2}" height="${R * 2}"${south ? ' transform="rotate(180)"' : ""}/>`
    + `<g transform="${flip ? "scale(-1 1)" : ""}">${sh}</g><circle r="${R}" fill="none" stroke="#9fb0e0" stroke-opacity=".22" stroke-width=".6"/></g>`
    + `${cloudy ? cloud("w", 'transform="translate(7 6) scale(.86)"') : ""}</svg>`;
}
