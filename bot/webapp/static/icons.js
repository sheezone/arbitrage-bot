// Unified icon style (owner 2026-12-14: "единый стиль иконок"): every UI emoji the app
// renders is swapped for a matching line icon in one neon style. Works as a DOM pass
// (MutationObserver) so app.js strings stay as they are; inputs/textareas are skipped.
(function () {
  "use strict";
  const P = {
    check: '<path d="M5 12.5l4.2 4.2L19 7"/>',
    cross: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    chart: '<path d="M4 20h16"/><rect x="5.5" y="11" width="3" height="7" rx=".8"/><rect x="10.5" y="7" width="3" height="11" rx=".8"/><rect x="15.5" y="4" width="3" height="14" rx=".8"/>',
    lock: '<rect x="5" y="10.5" width="14" height="9.5" rx="2.2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><circle cx="12" cy="15.2" r="1.2"/>',
    unlock: '<rect x="5" y="10.5" width="14" height="9.5" rx="2.2"/><path d="M8 10.5V8a4 4 0 0 1 7.6-1.8"/><circle cx="12" cy="15.2" r="1.2"/>',
    target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4.2"/><circle cx="12" cy="12" r=".9" fill="currentColor"/>',
    hourglass: '<path d="M7 3.5h10M7 20.5h10M8 3.5c0 4 4 5.5 4 8.5s-4 4.5-4 8.5M16 3.5c0 4-4 5.5-4 8.5s4 4.5 4 8.5"/>',
    fire: '<path d="M12 21c-3.9 0-6.5-2.6-6.5-6.2 0-3.3 2.4-5.2 3.6-8 .9 1.6 1.9 2.5 3 2.9.1-2.6 1.2-4.9 3-6.7.3 2.9 3.4 6 3.4 10 0 4.6-2.8 8-6.5 8z"/><path d="M12 21c-1.6 0-2.7-1.2-2.7-2.8 0-1.8 1.6-2.7 2.3-4.4 1.6 1.2 3.1 2.5 3.1 4.4 0 1.6-1.1 2.8-2.7 2.8z"/>',
    gem: '<path d="M4.5 9 8 4h8l3.5 5L12 20.5 4.5 9z"/><path d="M4.5 9h15M9.5 9 12 20.5 14.5 9M8 4l1.5 5M16 4l-1.5 5"/>',
    brain: '<path d="M9.5 4.5a2.6 2.6 0 0 0-2.6 2.4A2.7 2.7 0 0 0 5 9.6c0 .8.3 1.5.8 2A2.8 2.8 0 0 0 6.6 16a2.8 2.8 0 0 0 3 3.4c1 0 1.9-.6 2.4-1.4V5.9a2.5 2.5 0 0 0-2.5-1.4z"/><path d="M14.5 4.5a2.6 2.6 0 0 1 2.6 2.4A2.7 2.7 0 0 1 19 9.6c0 .8-.3 1.5-.8 2a2.8 2.8 0 0 1-.8 4.4 2.8 2.8 0 0 1-3 3.4c-1 0-1.9-.6-2.4-1.4"/><path d="M9 10.5c1 .3 2 .1 3-.6M15 13.5c-1-.3-2-.1-3 .6"/>',
    search: '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>',
    clipboard: '<rect x="5.5" y="4.5" width="13" height="16" rx="2"/><path d="M9 4.5V3.5h6v1M9 10h6M9 13.5h6M9 17h4"/>',
    calc: '<rect x="5.5" y="3.5" width="13" height="17" rx="2"/><rect x="8" y="6" width="8" height="3.5" rx=".6"/><path d="M8.5 13h.01M12 13h.01M15.5 13h.01M8.5 16.5h.01M12 16.5h.01M15.5 16.5h.01" stroke-width="2.4"/>',
    up: '<path d="M3.5 17l6-6 4 4 7-7.5"/><path d="M15 7.5h5.5V13"/>',
    down: '<path d="M3.5 7l6 6 4-4 7 7.5"/><path d="M15 16.5h5.5V11"/>',
    warn: '<path d="M12 4 21 19.5H3L12 4z"/><path d="M12 10v4.2M12 16.9h.01" stroke-width="2.2"/>',
    trophy: '<path d="M7.5 4h9v4.5a4.5 4.5 0 0 1-9 0V4z"/><path d="M7.5 5.5H4.8v1.2A3.3 3.3 0 0 0 8 10M16.5 5.5h2.7v1.2A3.3 3.3 0 0 1 16 10M12 13v3.5M8.5 20h7M9.5 20l.6-3.5h3.8l.6 3.5"/>',
    card: '<rect x="3" y="6" width="18" height="12.5" rx="2.2"/><path d="M3 10h18M6.5 15h4"/>',
    coins: '<ellipse cx="9" cy="7.5" rx="5" ry="2.3"/><path d="M4 7.5v3.6c0 1.3 2.2 2.3 5 2.3s5-1 5-2.3V7.5"/><path d="M10 15.8c.6.1 1.3.2 2 .2 2.8 0 5-1 5-2.3v-3.6M14 11.2c1.8-.2 3-.7 3-1.5"/><path d="M8 18.3c.9.4 2.1.7 3.5.7 2.8 0 5-1 5-2.3"/>',
    flag: '<path d="M5.5 21V4"/><path d="M5.5 4.5h12.5l-2.4 4 2.4 4H5.5"/>',
    timer: '<circle cx="12" cy="13.5" r="7"/><path d="M12 13.5V10M9.5 3h5M12 3v3.5M18 7.5l1.4-1.4"/>',
    robot: '<rect x="4.5" y="8" width="15" height="11" rx="3"/><path d="M12 8V5M12 4.5h.01" stroke-width="2.2"/><circle cx="9" cy="13" r="1.3"/><circle cx="15" cy="13" r="1.3"/><path d="M9.5 16.3h5M2.5 12.5v3M21.5 12.5v3"/>',
    bank: '<path d="M3.5 9 12 4.5 20.5 9z"/><path d="M5 9v8.5M9.5 9v8.5M14.5 9v8.5M19 9v8.5M3.5 20h17"/>',
    stop: '<circle cx="12" cy="12" r="8.5"/><path d="M6 6l12 12"/>',
    bolt: '<path d="M13 3 5.5 13.5h5.5l-1 7.5 7.5-10.5h-5.5z"/>',
    star: '<path d="M12 4l2.4 5 5.4.7-4 3.7 1 5.4L12 16.2l-4.8 2.6 1-5.4-4-3.7 5.4-.7z"/>',
    headset: '<path d="M4.5 13.5V12a7.5 7.5 0 0 1 15 0v1.5"/><rect x="3.5" y="13" width="4" height="6" rx="1.4"/><rect x="16.5" y="13" width="4" height="6" rx="1.4"/><path d="M18.5 19c0 1.3-1.6 2-4 2"/>',
    belloff: '<path d="M8 8a4 4 0 0 1 8 1v3.5l1.8 3.5H6.2L8 12.5V8z"/><path d="M10 19a2 2 0 0 0 4 0M4 4l16 16"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    people: '<circle cx="9" cy="9" r="3.2"/><path d="M3.5 19.5c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="16.5" cy="8" r="2.6"/><path d="M15.3 13.8c2.6-.3 4.6 1.3 5.2 4.6"/>',
    ticket: '<path d="M3.5 8.5V6.5h17v2a2.5 2.5 0 0 0 0 5v2h-17v-2a2.5 2.5 0 0 0 0-5z"/><path d="M14.5 6.5v11" stroke-dasharray="1.6 1.8"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3.5v2.3M12 18.2v2.3M3.5 12h2.3M18.2 12h2.3M6 6l1.6 1.6M16.4 16.4 18 18M6 18l1.6-1.6M16.4 7.6 18 6"/>',
    gift: '<rect x="4" y="9" width="16" height="4" rx="1"/><path d="M5.5 13v7h13v-7M12 9v11"/><path d="M12 9c-1.5-3.8-5.5-4-5.5-1.8C6.5 9 12 9 12 9zM12 9c1.5-3.8 5.5-4 5.5-1.8C17.5 9 12 9 12 9z"/>',
    camera: '<path d="M4 8.5h3.2L9 6h6l1.8 2.5H20v10.5H4z"/><circle cx="12" cy="13.5" r="3.5"/>',
    infinity: '<path d="M12 12c-2-2.8-3.6-4-5.3-4a4 4 0 0 0 0 8c1.7 0 3.3-1.2 5.3-4zm0 0c2 2.8 3.6 4 5.3 4a4 4 0 0 0 0-8c-1.7 0-3.3 1.2-5.3 4z"/>',
    megaphone: '<path d="M4 10v4h3l8 4.5V5.5L7 10H4z"/><path d="M18 9.5a3.5 3.5 0 0 1 0 5M7 14l1.5 5h2.5l-1.2-4.5"/>',
    refresh: '<path d="M19.5 11a7.5 7.5 0 0 0-13.4-4L4.5 9"/><path d="M4.5 4.5V9H9M4.5 13a7.5 7.5 0 0 0 13.4 4l1.6-2"/><path d="M19.5 19.5V15H15"/>',
    mail: '<rect x="3.5" y="6" width="17" height="12.5" rx="2"/><path d="m4 7 8 6 8-6"/>',
    note: '<path d="M14 3.5H6.5a1.5 1.5 0 0 0-1.5 1.5v14a1.5 1.5 0 0 0 1.5 1.5h11a1.5 1.5 0 0 0 1.5-1.5V8.5z"/><path d="M14 3.5v5h5M8.5 13h7M8.5 16.5h5"/>',
    medkit: '<rect x="3.5" y="7" width="17" height="12.5" rx="2.2"/><path d="M9 7V5h6v2M12 10.5v5.5M9.2 13.2h5.6"/>',
    globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.4 2.4 3.5 5.2 3.5 8.5s-1.1 6.1-3.5 8.5c-2.4-2.4-3.5-5.2-3.5-8.5S9.6 5.9 12 3.5z"/>',
    swords: '<path d="M4 4l9.5 9.5M4 4v3.5l8 8M4 4h3.5l8 8M20 4l-9.5 9.5M20 4v3.5l-3 3M20 4h-3.5l-3 3M6.5 15.5l2 2M15.5 17.5l2-2M5 19l2.5-2.5M19 19l-2.5-2.5"/>',
    rocket: '<path d="M12 3c3 2 4.5 5.3 4.5 9l-1.8 3.5H9.3L7.5 12C7.5 8.3 9 5 12 3z"/><circle cx="12" cy="9.5" r="1.7"/><path d="M9.3 15.5 7 19l3-.8M14.7 15.5 17 19l-3-.8M12 17.5V21"/>',
    home: '<path d="M4 11.2 12 4.5l8 6.7"/><path d="M6 9.8V19a1 1 0 0 0 1 1h3.5v-5.2h3V20H17a1 1 0 0 0 1-1V9.8"/>',
    plane: '<path d="M21 4 3 11l6.5 2.2L12 20l3-5.5 6-10.5z"/><path d="M9.5 13.2 21 4"/>',
    news: '<rect x="3.5" y="5" width="13.5" height="14.5" rx="1.5"/><path d="M17 8.5h3v9.5a1.5 1.5 0 0 1-3 0M6.5 8.5h7.5M6.5 12h7.5M6.5 15.5h4.5"/>',
    wave: '<path d="M8 13V6.5a1.4 1.4 0 0 1 2.8 0V11M10.8 10.5V5a1.4 1.4 0 0 1 2.8 0v5.5M13.6 10.5V6.3a1.4 1.4 0 0 1 2.8 0V14a6 6 0 0 1-6 6c-2 0-3.4-.9-4.6-2.5L3.8 14a1.4 1.4 0 0 1 2.2-1.7L8 14.5"/>',
    question: '<circle cx="12" cy="12" r="8.5"/><path d="M9.6 9.5a2.5 2.5 0 1 1 3.6 2.3c-.8.4-1.2 1-1.2 1.8v.6M12 16.9h.01" stroke-width="2"/>',
    scale: '<path d="M12 4v16M7.5 20h9M5 7h14M12 5.5 5 7M12 5.5 19 7"/><path d="M5 7l-2.5 6a2.5 2.5 0 0 0 5 0zM19 7l-2.5 6a2.5 2.5 0 0 0 5 0z"/>',
    upload: '<path d="M12 15V4M7.5 8.5 12 4l4.5 4.5M4.5 14.5v4a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-4"/>',
    goal: '<path d="M3 19V7h18v12"/><path d="M3 11h18M3 15h18M8 7v12M12 7v12M16 7v12" opacity=".55"/>',
    dice: '<rect x="4.5" y="4.5" width="15" height="15" rx="3"/><path d="M9 9h.01M15 9h.01M12 12h.01M9 15h.01M15 15h.01" stroke-width="2.6"/>',
    bulb: '<path d="M9 17.5h6M10 20.5h4M12 3.5a6 6 0 0 0-3.5 10.9c.4.3.5.7.5 1.1v2h5v-2c0-.4.2-.8.5-1.1A6 6 0 0 0 12 3.5z"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/>',
    tri_down: '<path d="M5 7h14l-7 11z"/>',
    chat: '<path d="M4.5 5.5h15v10.5H11l-4.5 3.5v-3.5h-2z"/>',
    grad: '<path d="M2.5 9.5 12 5l9.5 4.5L12 14z"/><path d="M6.5 11.5V16c1.6 1.6 3.5 2.4 5.5 2.4s3.9-.8 5.5-2.4v-4.5M21.5 9.5V15"/>',
    party: '<path d="M4 20l4.5-12.5 8 8z"/><path d="M13 4.5c.6 1.4.4 2.6-.5 3.5M17.5 7c1-.2 2 0 2.8.8M16 11.5c1.3-.5 2.6-.4 3.8.4M14.5 3.5h.01M20.5 4.5h.01M20.5 14.5h.01" stroke-width="2"/>',
    clover: '<path d="M12 12c-3.2-.6-5.2-2.3-5.2-4.5a2.5 2.5 0 0 1 5-.3l.2.3.2-.3a2.5 2.5 0 0 1 5 .3c0 2.2-2 3.9-5.2 4.5zm0 0c-.6 3.2-2.3 5.2-4.5 5.2a2.5 2.5 0 0 1-.3-5m4.8-.2c.6 3.2 2.3 5.2 4.5 5.2a2.5 2.5 0 0 0 .3-5M12 12l3 8.5"/>',
    user: '<circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20c.8-3.8 3.7-6 7.5-6s6.7 2.2 7.5 6"/>',
    phone: '<rect x="7" y="3" width="10" height="18" rx="2.2"/><path d="M11 18h2"/>',
    tap: '<path d="M10 13.5V6a1.5 1.5 0 0 1 3 0v5l4.2.9a2 2 0 0 1 1.6 2.3l-.8 4.3a2 2 0 0 1-2 1.5h-5a2 2 0 0 1-1.6-.8L6 16a1.5 1.5 0 0 1 2.3-1.9z"/><path d="M7.5 5.5A4.5 4.5 0 0 1 15.5 5"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    pause: '<rect x="6.5" y="5" width="3.8" height="14" rx="1"/><rect x="13.7" y="5" width="3.8" height="14" rx="1"/>',
    picture: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="m4 17.5 5-4.5 3.5 3 3-2.5 4.5 4"/>',
    puzzle: '<path d="M5 8h3.5a2 2 0 1 1 4 0H16v3.5a2 2 0 1 1 0 4V19H5v-3.5a2 2 0 1 0 0-4z"/>',
    handshake: '<path d="M2.5 10.5 6 7l3.5 1.5L12 7l3.5 1.5L18 7l3.5 3.5"/><path d="M6 11.5l4.5 4.5a1.4 1.4 0 0 0 2-2M10 13l3.5 3.5a1.4 1.4 0 0 0 2-2l-4-4M13 11.5l3 3a1.4 1.4 0 0 0 2-2l-4.5-4.5"/>',
    stadium: '<ellipse cx="12" cy="13" rx="9" ry="4.5"/><path d="M3 13v3.5c0 2.5 4 4.5 9 4.5s9-2 9-4.5V13"/><ellipse cx="12" cy="13" rx="4.5" ry="2"/><path d="M12 8.5V3l3 1.3-3 1.3"/>',
    rain: '<path d="M7 15.5a4.5 4.5 0 0 1 .5-9 5.5 5.5 0 0 1 10.4 1.6A3.8 3.8 0 0 1 17.5 15.5z"/><path d="M8.5 18l-1 2.5M12.5 18l-1 2.5M16.5 18l-1 2.5"/>',
    tired: '<circle cx="12" cy="12" r="8.5"/><path d="M8 10.5h2.5M13.5 10.5H16M9.5 15.5h5"/>',
    wind: '<path d="M3.5 9h11a2.5 2.5 0 1 0-2.5-2.5M3.5 13h15a2.5 2.5 0 1 1-2.5 2.5M3.5 17h7"/>',
    // sports (same strokes as the app's own sport icons)
    football: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.6 15.1 9.9 13.9 13.6H10.1L8.9 9.9 12 7.6Z"/><path d="M12 7.6V3.5M15.1 9.9l3.9-1.3M13.9 13.6l2.4 3.3M10.1 13.6l-2.4 3.3M8.9 9.9 5 8.6"/>',
    basketball: '<circle cx="12" cy="12" r="8.5"/><path d="M3.8 12h16.4M12 3.5v17M6 5.3c2.4 2.6 2.4 11.8 0 13.4M18 5.3c-2.4 2.6-2.4 11.8 0 13.4"/>',
    hockey: '<path d="M5 3.5l6.5 12.5h5.5"/><path d="M19 3.5 12.5 16H7"/><ellipse cx="12" cy="19.6" rx="3.4" ry="1.3" fill="currentColor"/>',
    tennis: '<circle cx="12" cy="12" r="8.5"/><path d="M5.5 6.5c3 2.8 3 8.2 0 11M18.5 6.5c-3 2.8-3 8.2 0 11"/>',
    glove: '<path d="M7.2 11.8V7.8a4.8 4.8 0 0 1 9.6 0v5.5a4.8 4.8 0 0 1-4.8 4.8H10a2.8 2.8 0 0 1-2.8-2.8"/><path d="M7.2 11.8c-1.5-1-3.1.2-2.6 1.9.5 1.4 1.8 2 2.9 1.6M8 18.5h8v2.5H8z"/>',
    gamepad: '<path d="M6.5 8h11a3.5 3.5 0 0 1 3.4 4.3l-1 4.2a2.3 2.3 0 0 1-4 .9L14.5 16h-5l-1.4 1.4a2.3 2.3 0 0 1-4-.9l-1-4.2A3.5 3.5 0 0 1 6.5 8z"/><path d="M8 10.5v3M6.5 12h3M15.5 11.5h.01M17 13h.01" stroke-width="2"/>',
    pingpong: '<ellipse cx="9" cy="9.5" rx="5.3" ry="6.2"/><path d="M9 15.7v4.8"/><circle cx="18" cy="7" r="2"/>',
    volleyball: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.6c2.5 2.4 2.5 6.4 0 8.4-2.5 2-2.5 6 0 8.4M4 9c3.2-.8 6.6.8 8 3 1.4 2.2 4.8 3.8 8 3"/>',
  };
  // emoji -> [icon, tone]; tones colour by meaning, the rest share the neon violet
  const MAP = {
    "✅": ["check", "ok"], "❌": ["cross", "bad"], "📊": ["chart"], "🔒": ["lock", "gold"], "🔓": ["unlock", "gold"],
    "🎯": ["target", "pink"], "⏳": ["hourglass"], "🔥": ["fire", "hot"], "💎": ["gem", "cyan"], "🧠": ["brain", "pink"],
    "🔍": ["search"], "🔎": ["search"], "📋": ["clipboard"], "🧮": ["calc"], "📈": ["up", "ok"], "📉": ["down", "bad"],
    "⚠": ["warn", "gold"], "🏆": ["trophy", "gold"], "💳": ["card"], "💰": ["coins", "gold"], "🏁": ["flag", "pink"],
    "⏱": ["timer"], "🤖": ["robot", "cyan"], "🏦": ["bank"], "⛔": ["stop", "bad"], "⚡": ["bolt", "gold"],
    "⭐": ["star", "gold"], "🎧": ["headset"], "🔕": ["belloff"], "🕒": ["clock"], "👥": ["people"], "🎟": ["ticket"],
    "⚙": ["gear"], "🎁": ["gift", "pink"], "📸": ["camera"], "📷": ["camera"], "♾": ["infinity", "cyan"], "📢": ["megaphone"],
    "📣": ["megaphone"], "🔄": ["refresh"], "🔁": ["refresh"], "📨": ["mail"], "📝": ["note"], "🚑": ["medkit", "bad"],
    "🩹": ["medkit", "bad"], "🌐": ["globe"], "⚔": ["swords"], "🚀": ["rocket", "pink"], "🏠": ["home"], "✈": ["plane"],
    "📰": ["news"], "👋": ["wave"], "❓": ["question"], "⚖": ["scale"], "📤": ["upload"], "🥅": ["goal"], "🎲": ["dice"],
    "💡": ["bulb", "gold"], "📅": ["calendar"], "🗓": ["calendar"], "🔻": ["tri_down", "bad"], "💬": ["chat"], "🎓": ["grad"],
    "🖼": ["picture"], "🎉": ["party", "pink"], "🍀": ["clover", "ok"], "👤": ["user"], "📱": ["phone"], "👆": ["tap"],
    "☀": ["sun", "gold"], "⏸": ["pause"], "🧩": ["puzzle"], "🤝": ["handshake"], "🏟": ["stadium"], "🌧": ["rain"],
    "😮‍💨": ["tired"], "💨": ["wind"],
    "⚽": ["football"], "🏀": ["basketball"], "🏒": ["hockey"], "🎾": ["tennis"], "🥊": ["glove"], "🎮": ["gamepad"],
    "🏓": ["pingpong"], "🏐": ["volleyball"],
  };
  const keys = Object.keys(MAP).sort((a, b) => b.length - a.length)
    .map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const RE = new RegExp(`(?:${keys.join("|")})\\uFE0F?`, "gu");
  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "SVG", "CANVAS", "OPTION", "TITLE"]);

  function svg(name, tone) {
    return `<svg class="ic${tone ? " ic-" + tone : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name]}</svg>`;
  }
  function fixText(node) {
    const t = node.nodeValue;
    RE.lastIndex = 0;
    if (!t || !RE.test(t)) return;
    const p = node.parentNode;
    if (!p || SKIP.has(p.nodeName.toUpperCase()) || p.closest && p.closest("[data-noicon],.crest,.team-flag,svg")) return;
    RE.lastIndex = 0;
    const html = t.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]))
      .replace(RE, (m) => { const e = MAP[m.replace(/️$/, "")]; return e ? svg(e[0], e[1]) : m; });
    // one wrapper per text node: flex rows (space-between headers) keep icon + text together
    const span = document.createElement("ic-t");  // own tag: no "X span" rule can restyle it
    span.innerHTML = html;
    p.replaceChild(span, node);
  }
  function walk(root) {
    if (root.nodeType === 3) return fixText(root);
    if (root.nodeType !== 1 || SKIP.has(root.nodeName.toUpperCase())) return;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const list = [];
    while (w.nextNode()) list.push(w.currentNode);
    list.forEach(fixText);
  }
  function start() {
    walk(document.body);
    new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "characterData") fixText(m.target);
        else m.addedNodes.forEach(walk);
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
