// New-year garland (owner 2026-12-11: «гирлянды» → «реалистичнее» → «кучнее» →
// «реалистичнее и качества прибавить»). Canvas at full devicePixelRatio: twisted wire,
// glass C7-style bulbs with highlights, a hot filament core and bloom; the string runs
// controller modes (chase / breathe / twinkle). Decoration only.
(function () {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const H = 44;
  const st = document.createElement("style");
  st.textContent = `#w-garland{position:fixed;top:0;left:0;width:100%;height:${H}px;pointer-events:none;z-index:20}`;
  document.head.appendChild(st);
  const COLORS = [[255, 48, 64], [255, 190, 30], [40, 215, 110], [50, 150, 255], [190, 90, 255], [255, 120, 30]];
  const c = document.createElement("canvas");
  c.id = "w-garland";
  const ctx = c.getContext("2d");
  let W = 0, dpr = 1, bulbs = [], wireA = [], wireB = [];

  function rnd(i) { const s = Math.sin(i * 12.9898 + 4.1) * 43758.5453; return s - Math.floor(s); }

  function layout() {
    dpr = Math.min(window.devicePixelRatio || 1, 3);
    W = innerWidth;
    c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
    const spans = Math.max(2, Math.round(W / 170)), sw = W / spans, sag = 6;
    const y = (x) => 2 + sag * Math.sin(Math.PI * (((x % sw) + sw) % sw) / sw);
    const dy = (x) => sag * Math.PI / sw * Math.cos(Math.PI * (((x % sw) + sw) % sw) / sw);
    wireA = []; wireB = [];
    for (let x = -2; x <= W + 2; x += 1.5) {
      wireA.push([x, y(x) + Math.sin(x / 2.4) * 0.7]);
      wireB.push([x, y(x) + 0.9 - Math.sin(x / 2.4) * 0.7]);
    }
    const n = Math.max(18, Math.round(W / 15));
    bulbs = [];
    for (let i = 0; i < n; i++) {
      const r = rnd(i), x = (i + 0.5) * W / n + (r - 0.5) * 3;
      bulbs.push({
        x, y: y(x) + 0.5, i, col: COLORS[i % COLORS.length], ph: r * 6.28,
        ang: Math.atan(dy(x)) * 0.6 + (i % 2 ? 1 : -1) * (0.2 + r * 0.3),
        s: 0.62 + r * 0.14,
      });
    }
  }

  function bulbPath(s) {
    const p = new Path2D();
    p.moveTo(-2.4 * s, 5 * s);
    p.bezierCurveTo(-5.6 * s, 8.5 * s, -5.2 * s, 15.5 * s, 0, 19.5 * s);
    p.bezierCurveTo(5.2 * s, 15.5 * s, 5.6 * s, 8.5 * s, 2.4 * s, 5 * s);
    p.closePath();
    return p;
  }

  function drawBulb(b, k) {
    const [r, g, bl] = b.col, s = b.s;
    ctx.save();
    ctx.translate(b.x, b.y);
    ctx.rotate(b.ang);
    // bloom
    const halo = ctx.createRadialGradient(0, 13 * s, 0, 0, 13 * s, 20 * s);
    halo.addColorStop(0, `rgba(${r},${g},${bl},${0.6 * k * k})`);
    halo.addColorStop(0.45, `rgba(${r},${g},${bl},${0.2 * k * k})`);
    halo.addColorStop(1, `rgba(${r},${g},${bl},0)`);
    ctx.fillStyle = halo;
    ctx.fillRect(-22 * s, -8 * s, 44 * s, 44 * s);
    // glass body: dim when off, saturated with a white-hot centre when lit
    const p = bulbPath(s), lit = 0.25 + 0.75 * k;
    const body = ctx.createRadialGradient(-1 * s, 11 * s, 0.3, 0, 12 * s, 9 * s);
    body.addColorStop(0, `rgb(${Math.min(255, r + 200 * k) | 0},${Math.min(255, g + 200 * k) | 0},${Math.min(255, bl + 200 * k) | 0})`);
    body.addColorStop(0.35, `rgb(${r * lit | 0},${g * lit | 0},${bl * lit | 0})`);
    body.addColorStop(1, `rgb(${r * lit * 0.35 | 0},${g * lit * 0.35 | 0},${bl * lit * 0.35 | 0})`);
    ctx.fillStyle = body;
    ctx.fill(p);
    ctx.strokeStyle = "rgba(0,0,0,0.35)"; ctx.lineWidth = 0.5;
    ctx.stroke(p);
    // filament
    if (k > 0.2) {
      ctx.shadowColor = `rgb(${r},${g},${bl})`;
      ctx.shadowBlur = 6 * k * dpr;
      ctx.fillStyle = `rgba(255,250,235,${0.85 * k})`;
      ctx.beginPath(); ctx.ellipse(0, 11.5 * s, 1.1 * s, 2.6 * s, 0, 0, 6.29); ctx.fill();
      ctx.shadowBlur = 0;
    }
    // specular highlights
    ctx.fillStyle = "rgba(255,255,255,0.75)";
    ctx.beginPath(); ctx.ellipse(-2 * s, 9.5 * s, 0.75 * s, 2.6 * s, 0.25, 0, 6.29); ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.35)";
    ctx.beginPath(); ctx.arc(1.8 * s, 15.5 * s, 0.7 * s, 0, 6.29); ctx.fill();
    // socket with ribs
    const sock = ctx.createLinearGradient(-3 * s, 0, 3 * s, 0);
    sock.addColorStop(0, "#0d2214"); sock.addColorStop(0.45, "#3e7a50"); sock.addColorStop(1, "#0a1a10");
    ctx.fillStyle = sock;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(-2.9 * s, -0.5 * s, 5.8 * s, 6 * s, 1.2 * s); else ctx.rect(-2.9 * s, -0.5 * s, 5.8 * s, 6 * s);
    ctx.fill();
    ctx.strokeStyle = "rgba(0,0,0,0.45)"; ctx.lineWidth = 0.4;
    for (let j = 1; j < 4; j++) { ctx.beginPath(); ctx.moveTo(-2.9 * s, j * 1.4 * s); ctx.lineTo(2.9 * s, j * 1.4 * s); ctx.stroke(); }
    ctx.restore();
  }

  function wire(pts, col, w) {
    ctx.strokeStyle = col; ctx.lineWidth = w; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke();
  }

  const t0 = performance.now();
  let running = false;
  function frame(now) {
    if (document.hidden) { running = false; return; }
    const t = (now - t0) / 1000, mode = Math.floor(t / 9) % 3;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    wire(wireB, "#0f2617", 1.4);
    wire(wireA, "#2a5a36", 1.2);
    for (const b of bulbs) {
      let k;
      if (mode === 0) k = 0.5 + 0.5 * Math.sin(t * 5 - b.i * 0.45);
      else if (mode === 1) k = 0.55 + 0.45 * Math.sin(t * 1.3 + (b.i % 6) * 1.05);
      else k = Math.sin(t * 7 + b.ph * 3) > 0.93 ? 0.15 : 0.82 + 0.18 * Math.sin(t * 11 + b.ph);
      drawBulb(b, Math.max(0.1, Math.min(1, k)));
    }
    requestAnimationFrame(frame);
  }
  const run = () => { if (!running) { running = true; requestAnimationFrame(frame); } };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) run(); });

  const start = () => { document.body.appendChild(c); layout(); addEventListener("resize", layout); run(); };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
