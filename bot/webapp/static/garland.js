// New-year garland (owner 2026-12-11 «гирлянды», then «реалистичнее»): a twisted wire
// sagging between hooks, glass bulbs on sockets hanging along the wire, each with its
// own glow that flickers/chases like a real string. Decoration only.
(function () {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const st = document.createElement("style");
  st.textContent = "#w-garland{position:fixed;top:0;left:0;right:0;height:34px;pointer-events:none;z-index:20}" +
    "#w-garland svg{width:100%;height:100%;overflow:visible;display:block}";
  document.head.appendChild(st);
  const COLORS = [[255, 60, 70], [255, 196, 40], [60, 220, 120], [70, 170, 255], [200, 110, 255]];
  const host = document.createElement("div");
  host.id = "w-garland";
  let bulbs = [];

  function draw() {
    const W = innerWidth, spans = Math.max(2, Math.round(W / 180)), sag = 7;
    const sw = W / spans;
    const y = (x) => 1 + sag * Math.sin(Math.PI * ((x % sw) / sw));
    const dy = (x) => sag * Math.PI / sw * Math.cos(Math.PI * ((x % sw) / sw));
    let a = "M0 1", b = "M0 2";
    for (let x = 0; x <= W; x += 4) {
      a += ` L${x} ${(y(x) + Math.sin(x / 3) * 0.6).toFixed(2)}`;
      b += ` L${x} ${(y(x) + 0.8 - Math.sin(x / 3) * 0.6).toFixed(2)}`;
    }
    const n = Math.max(8, Math.round(W / 30));
    let defs = "", g = "";
    COLORS.forEach((c, i) => {
      const [r, gg, bb] = c;
      defs += `<radialGradient id="gb${i}" cx="38%" cy="35%" r="70%">
        <stop offset="0" stop-color="rgb(255,255,255)" stop-opacity=".95"/>
        <stop offset=".18" stop-color="rgb(${Math.min(255, r + 80)},${Math.min(255, gg + 80)},${Math.min(255, bb + 80)})"/>
        <stop offset=".6" stop-color="rgb(${r},${gg},${bb})"/>
        <stop offset="1" stop-color="rgb(${r >> 1},${gg >> 1},${bb >> 1})"/></radialGradient>
        <radialGradient id="gh${i}"><stop offset="0" stop-color="rgb(${r},${gg},${bb})" stop-opacity=".75"/>
        <stop offset="1" stop-color="rgb(${r},${gg},${bb})" stop-opacity="0"/></radialGradient>`;
    });
    defs += `<linearGradient id="gsock" x1="0" x2="1"><stop offset="0" stop-color="#1b3a25"/><stop offset=".5" stop-color="#3f6e4c"/><stop offset="1" stop-color="#12261a"/></linearGradient>`;
    for (let i = 0; i < n; i++) {
      const x = (i + 0.5) * W / n, yy = y(x), ci = i % COLORS.length;
      const ang = (Math.atan(dy(x)) * 180 / Math.PI) * 0.6 + (i % 2 ? 9 : -9);
      g += `<g transform="translate(${x.toFixed(1)} ${yy.toFixed(1)}) rotate(${ang.toFixed(1)})">
        <circle class="h" cx="0" cy="14" r="13" fill="url(#gh${ci})"/>
        <rect x="-2.6" y="0" width="5.2" height="5.5" rx="1.2" fill="url(#gsock)"/>
        <path class="g" d="M-3.2 5.2 C-5.4 9 -4.6 15.5 0 19 C4.6 15.5 5.4 9 3.2 5.2 Z" fill="url(#gb${ci})"/>
        <ellipse cx="-1.3" cy="9.5" rx=".9" ry="2.4" fill="#fff" opacity=".55"/></g>`;
    }
    host.innerHTML = `<svg viewBox="0 0 ${W} 34" preserveAspectRatio="none"><defs>${defs}</defs>
      <path d="${a}" stroke="#163020" stroke-width="1.4" fill="none"/>
      <path d="${b}" stroke="#25472f" stroke-width="1.2" fill="none"/>${g}</svg>`;
    bulbs = [...host.querySelectorAll("svg > g")].map((el, i) => ({
      h: el.querySelector(".h"), gl: el.querySelector(".g"), i, ph: Math.random() * 6.28,
    }));
  }

  // modes like a real controller: chase wave, slow breathing, sparkle -- switching every ~8 s
  let t0 = performance.now();
  function tick(now) {
    const t = (now - t0) / 1000, mode = Math.floor(t / 8) % 3;
    for (const b of bulbs) {
      let k;
      if (mode === 0) k = 0.5 + 0.5 * Math.sin(t * 4 - b.i * 0.7);
      else if (mode === 1) k = 0.55 + 0.45 * Math.sin(t * 1.3 + (b.i % 5) * 1.25);
      else k = Math.random() < 0.06 ? 0.15 : 0.75 + 0.25 * Math.sin(t * 9 + b.ph);
      k = Math.max(0.12, Math.min(1, k));
      b.h.setAttribute("opacity", (k * k).toFixed(2));
      b.gl.setAttribute("opacity", (0.45 + 0.55 * k).toFixed(2));
    }
    requestAnimationFrame(tick);
  }
  const start = () => {
    document.body.appendChild(host); draw();
    addEventListener("resize", draw);
    requestAnimationFrame(tick);
  };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
