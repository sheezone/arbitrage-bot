// New-year garland (owner 2026-12-11 «добавь динамические гирлянды»): a sagging wire
// along the top edge with glowing bulbs that run colour waves. Decoration only.
(function () {
  const css = `
#w-garland { position: fixed; top: 0; left: 0; right: 0; height: 34px; pointer-events: none; z-index: 20; }
#w-garland svg { width: 100%; height: 100%; overflow: visible; }
#w-garland .b { transform-box: fill-box; transform-origin: 50% 0; animation: gSwing 3s ease-in-out infinite; }
#w-garland .b circle { animation: gBlink 1.6s ease-in-out infinite; }
@keyframes gBlink { 0%,100% { opacity: 1; filter: brightness(1.25) } 50% { opacity: .35; filter: brightness(.7) } }
@keyframes gSwing { 0%,100% { transform: rotate(-6deg) } 50% { transform: rotate(6deg) } }
@media (prefers-reduced-motion: reduce) { #w-garland * { animation: none !important } }`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  const COLORS = ["#ff4d6d", "#ffd23f", "#3ddc97", "#4cc9f0", "#b26bff"];
  const host = document.createElement("div"); host.id = "w-garland";
  function draw() {
    const W = innerWidth, n = Math.max(8, Math.round(W / 34)), sag = 12;
    const y = (x) => 4 + sag * Math.sin(Math.PI * ((x % (W / 3)) / (W / 3)));
    let wire = "M0 4";
    for (let x = 0; x <= W; x += 6) wire += ` L${x} ${y(x).toFixed(1)}`;
    let bulbs = "";
    for (let i = 0; i < n; i++) {
      const x = (i + 0.5) * W / n, yy = y(x), c = COLORS[i % COLORS.length];
      const d = (i * 0.17).toFixed(2), sw = (i % 3) * 0.4;
      bulbs += `<g class="b" style="animation-delay:-${sw}s"><rect x="${x - 2.5}" y="${yy}" width="5" height="4" rx="1" fill="#2a2a35"/>
        <circle cx="${x}" cy="${yy + 9}" r="4.5" fill="${c}" style="animation-delay:-${d}s;filter:drop-shadow(0 0 6px ${c})"/></g>`;
    }
    host.innerHTML = `<svg viewBox="0 0 ${W} 34" preserveAspectRatio="none"><path d="${wire}" stroke="#1d3b2a" stroke-width="1.6" fill="none"/>${bulbs}</svg>`;
  }
  const start = () => { document.body.appendChild(host); draw(); addEventListener("resize", draw); };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
