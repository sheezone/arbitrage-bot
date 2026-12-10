// New-year garland (owner 2026-12-11: «гирлянды» → «реалистичнее» → «кучнее» →
// «реалистичнее и качества прибавить»). Canvas at full devicePixelRatio: twisted wire,
// glass C7-style bulbs with highlights, a hot filament core and bloom; the string runs
// controller modes (chase / breathe / twinkle). Decoration only.
(function () {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const H = 44, PAD_T = 8, PAD_B = 20;  // canvas extends above/below the ticker strip
  const st = document.createElement("style");
  st.textContent = `#w-garland{position:fixed;left:0;top:0;pointer-events:none;z-index:18;display:none}`;
  document.head.appendChild(st);
  const COLORS = [[255, 48, 64], [255, 190, 30], [40, 215, 110], [50, 150, 255], [190, 90, 255], [255, 120, 30]];
  const c = document.createElement("canvas");
  c.id = "w-garland";
  const ctx = c.getContext("2d");
  let W = 0, dpr = 1, bulbs = [], wireA = [], wireB = [];

  function rnd(i) { const s = Math.sin(i * 12.9898 + 4.1) * 43758.5453; return s - Math.floor(s); }

  // Wrapped around the home ticker strip (owner 2026-12-11 «обмотай об эту полосу»):
  // a helix -- front strands cross the strip diagonally, short loops show where the wire
  // goes round the top and bottom edges; bulbs ride the front strands and hang below.
  let CW = 0, CH = 0, segs = [], tickerEl = null;
  function layout() {
    dpr = Math.min(window.devicePixelRatio || 1, 3);
    if (!tickerEl) return;
    const r = tickerEl.getBoundingClientRect();
    CW = Math.round(r.width) + 8; CH = Math.round(r.height) + PAD_T + PAD_B;
    W = CW;
    c.width = Math.round(CW * dpr); c.height = Math.round(CH * dpr);
    c.style.width = CW + "px"; c.style.height = CH + "px";
    const top = PAD_T, bot = PAD_T + r.height, P = 30;
    segs = []; bulbs = [];
    let i = 0;
    for (let x0 = -6; x0 < CW; x0 += P, i++) {
      const front = [], loopT = [], loopB = [];
      for (let t = 0; t <= 1.0001; t += 0.04) {  // front strand, slight bow
        const x = x0 + P * 0.55 * t, y = top - 2 + (bot - top + 4) * t + Math.sin(t * Math.PI) * 1.5;
        front.push([x, y]);
      }
      for (let t = 0; t <= 1.0001; t += 0.1) {  // round the bottom edge, then back up behind
        loopB.push([x0 + P * 0.55 + P * 0.12 * t, bot + 2 + Math.sin(t * Math.PI) * 2.2]);
        loopT.push([x0 - P * 0.12 * (1 - t), top - 2 - Math.sin(t * Math.PI) * 2.2]);
      }
      segs.push(front, loopB, loopT);
      const rr = rnd(i);
      // one bulb on the strand, one hanging off the bottom turn
      const mid = front[Math.round(front.length * (0.35 + rr * 0.2))];
      bulbs.push({ x: mid[0], y: mid[1] - 1, i: i * 2, col: COLORS[(i * 2) % COLORS.length], ph: rr * 6.28,
        ang: -1.1 + rr * 0.5, s: 0.55 + rr * 0.1 });
      const lb = loopB[5];
      bulbs.push({ x: lb[0], y: lb[1], i: i * 2 + 1, col: COLORS[(i * 2 + 1) % COLORS.length], ph: rr * 3.1,
        ang: (rr - 0.5) * 0.5, s: 0.6 + rr * 0.12 });
    }
  }
  function place() {
    tickerEl = document.getElementById("home-ticker");
    if (!tickerEl || tickerEl.hidden || !tickerEl.offsetParent) { c.style.display = "none"; return false; }
    const r = tickerEl.getBoundingClientRect();
    const head = document.querySelector(".topbar");
    const hb = head ? head.getBoundingClientRect().bottom : 0;
    if (r.bottom < hb || r.top > innerHeight) { c.style.display = "none"; return false; }
    if (Math.round(r.width) + 8 !== CW) layout();
    c.style.display = "block";
    c.style.transform = `translate(${r.left - 4}px, ${r.top - PAD_T}px)`;
    // don't paint over the sticky header when the strip scrolls under it
    const cut = Math.max(0, hb - (r.top - PAD_T));
    c.style.clipPath = cut ? `inset(${cut}px 0 0 0)` : "";
    return true;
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
    if (!place()) { requestAnimationFrame(frame); return; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, CW, CH);
    for (const sg of segs) { wire(sg, "#0f2617", 1.9); wire(sg.map(([x, y]) => [x - 0.4, y - 0.4]), "#2f6a3e", 0.9); }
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

  const start = () => { document.body.appendChild(c); addEventListener("resize", () => { CW = 0; }); run(); };
  document.body ? start() : addEventListener("DOMContentLoaded", start);
})();
