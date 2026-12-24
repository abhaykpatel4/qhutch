// Draws one chart as SVG: columns, stacked columns, bars or lines. One value axis, up to 8 series, no library.
const NS = 'http://www.w3.org/2000/svg';
export const FONT = '"Segoe UI",system-ui,sans-serif'; // the page's own fonts are not available inside a saved picture
export const THEMES = {
  light: { bg: '#ffffff', ink: '#15232e', soft: '#4d6070', grid: '#d3dde5', head: '#f1f5f8', other: '#8a98a3', series: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'] },
  dark: { bg: '#16232d', ink: '#dfe8ee', soft: '#9db0bd', grid: '#30444f', head: '#1c2c38', other: '#8a98a3', series: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'] },
};
export const MAX_SERIES = 8;

const ctx = document.createElement('canvas').getContext('2d');
export const width = (t, size = 12, weight = 400) => { ctx.font = `${weight} ${size}px ${FONT}`; return ctx.measureText(t).width; };
export function fit(t, room, size = 12, weight = 400) {
  if (width(t, size, weight) <= room) return t;
  let a = 0, b = t.length;
  while (a < b) { const m = (a + b + 1) >> 1; if (width(t.slice(0, m) + '…', size, weight) <= room) a = m; else b = m - 1; }
  return a ? t.slice(0, a) + '…' : '';
}
export function el(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}
export const label = (x, y, t, fill, o = {}) => el('text', { x, y, fill, 'font-size': o.size || 12, 'font-weight': o.weight, 'text-anchor': o.anchor, 'font-family': FONT }, t);

/** 12.9K, 4.2M; in full below 10,000. */
export function compact(n) {
  const a = Math.abs(n);
  if (a < 1e4) return (+n.toPrecision(6)).toLocaleString('en-IN', { maximumFractionDigits: 4 });
  const [d, u] = a < 1e6 ? [1e3, 'K'] : a < 1e9 ? [1e6, 'M'] : a < 1e12 ? [1e9, 'B'] : [1e12, 'T'];
  return (+(n / d).toPrecision(4)).toLocaleString('en-IN') + u;
}
export function ticks(lo, hi, want = 5) {
  if (lo === hi) { if (lo === 0) hi = 1; else if (lo > 0) lo = 0; else hi = 0; }
  const raw = (hi - lo) / want, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].find(m => m * p >= raw * 0.999) * p;
  const out = [];
  for (let i = Math.floor(lo / step + 1e-9); ; i++) { out.push(+(i * step).toPrecision(12)); if (i * step >= hi - step * 1e-9) break; }
  return out;
}
/** 2026, 2026-Q4, 2026-12 or 2026-12-24 as a time; null for anything else. */
export function time(t) {
  const m = /^(\d{4})(?:-Q([1-4])|-(\d\d)(?:-(\d\d))?)?$/.exec(t || '');
  return m ? Date.UTC(+m[1], m[2] ? (m[2] - 1) * 3 : (m[3] || 1) - 1, +(m[4] || 1)) : null;
}
/** A bar whose far end is rounded and whose foot, on the zero line, is square. */
function bar(x, y, w, h, end) {
  const r = Math.min(4, w / 2, h / 2);
  if (w <= 0 || h <= 0) return '';
  if (!end || r < 1) return `M${x} ${y}h${w}v${h}h${-w}z`;
  if (end === 'up') return `M${x} ${y + h}v${r - h}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`;
  if (end === 'down') return `M${x} ${y}v${h - r}q0 ${r} ${r} ${r}h${w - 2 * r}q${r} 0 ${r} ${-r}v${r - h}z`;
  if (end === 'right') return `M${x} ${y}h${w - r}q${r} 0 ${r} ${r}v${h - 2 * r}q0 ${r} ${-r} ${r}h${r - w}z`;
  return `M${x + w} ${y}h${r - w}q${-r} 0 ${-r} ${r}v${h - 2 * r}q0 ${r} ${r} ${r}h${w - r}z`;
}

/** Black or white, whichever reads better on this colour. */
const onto = c => { const v = [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16) / 255).map(x => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2] > .3 ? '#111' : '#fff'; };

/** Parts of one whole: d.series[0].vals, all above zero, largest first. The list beside it carries names and numbers. */
function pie(d, W, H, c, top, add, foot) {
  const v = d.series[0].vals, sum = v.reduce((a, b) => a + b, 0), color = i => d.cats[i] === d.other ? c.other : c.series[i % MAX_SERIES], side = W > 620;
  const room = H - top - foot - 24, R = Math.max(60, Math.min(room / (side ? 2 : 2.9), side ? W * .27 : W / 2 - 30)), cx = side ? R + 34 : W / 2, cy = top + 12 + R + (side ? Math.max(0, room / 2 - R) : 0), slots = [];
  let a = -Math.PI / 2;
  v.forEach((x, i) => {
    const w = x / sum * 2 * Math.PI, b = a + w, p = (t, r = R) => `${(cx + r * Math.cos(t)).toFixed(2)} ${(cy + r * Math.sin(t)).toFixed(2)}`, m = a + w / 2, from = a;
    add(v.length === 1 ? el('circle', { cx, cy, r: R, fill: color(i), 'data-cat': i }) : el('path', { d: `M${cx} ${cy}L${p(a)}A${R} ${R} 0 ${w > Math.PI ? 1 : 0} 1 ${p(b)}z`, fill: color(i), stroke: c.bg, 'stroke-width': 2, 'stroke-linejoin': 'round', 'data-cat': i }));
    if (x / sum > .055) add(label(cx + R * .7 * Math.cos(m), cy + R * .7 * Math.sin(m) + 4, `${Math.round(x / sum * 100)}%`, onto(color(i)), { anchor: 'middle', weight: 600, size: 13 }));
    const hit = (px, py) => { const r = Math.hypot(px - cx, py - cy), t = Math.atan2(py - cy, px - cx); return r <= R && ((t - from) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) < w; };
    slots.push({ x: 0, y: cy + R * .5 * Math.sin(m), w: 0, h: 0, at: cx + R * .5 * Math.cos(m), hit });
    a = b;
  });
  const lx = side ? cx + R + 44 : 24, line = 25, ly = side ? cy - v.length * line / 2 + 16 : cy + R + 30, wide = W - lx - 20;
  v.forEach((x, i) => {
    const y = ly + i * line, n = `${d.fmt(x)}`, share = `${(x / sum * 100).toFixed(1)}%`, nw = Math.max(...v.map(q => width(d.fmt(q), 13, 600))) + 14, end = Math.min(lx + wide, lx + 420);
    add(el('rect', { x: lx, y: y - 10, width: 12, height: 12, rx: 3, fill: color(i) }));
    add(label(lx + 20, y, fit(d.cats[i], end - lx - 20 - nw - 58, 13), c.ink, { size: 13 }));
    if (!d.unit) add(label(end - 56, y, n, c.ink, { size: 13, weight: 600, anchor: 'end' }));
    add(label(end, y, share, c.soft, { size: 13, anchor: 'end' }));
  });
  return slots;
}

/** d: { kind: 'column'|'stacked'|'bar'|'line'|'pie', cats: [text], series: [{ name, vals: [number|null], other }], title, note, fmt }
 *  Returns { svg, slots: [{ x, y, w, h, at }], line } where slots are the areas that answer to the pointer. */
export function draw(d, W, H, c) {
  const S = d.series, n = d.cats.length, many = S.length > 1, stacked = d.kind === 'stacked', flat = d.kind === 'bar', line = d.kind === 'line';
  const color = i => S[i].other ? c.other : c.series[i % MAX_SERIES], fmt = d.fmt || compact;
  const tick = v => compact(v) + (d.unit ? '%' : '');
  const g = [], add = e => (g.push(e), e);
  let top = 14;
  if (d.title) { add(label(16, top + 14, fit(d.title, W - 32, 17, 700), c.ink, { size: 17, weight: 700 })); top += 30; }
  if (d.kind === 'pie') {
    const slots = pie(d, W, H, c, top, add, d.note ? 26 : 0);
    if (d.note) add(label(16, H - 10, fit(d.note, W - 32, 11), c.soft, { size: 11 }));
    const svg = el('svg', { xmlns: NS, width: W, height: H, viewBox: `0 0 ${W} ${H}` });
    svg.append(el('rect', { width: W, height: H, fill: c.bg }), ...g);
    return { svg, slots, line: false };
  }
  if (many) { // legend
    let x = 16;
    top += 4;
    S.forEach((s, i) => {
      const t = fit(s.name, Math.min(220, W - 60)), w = width(t) + 34;
      if (x + w > W - 8 && x > 16) { x = 16; top += 20; }
      add(line ? el('path', { d: `M${x} ${top + 6}h14`, stroke: color(i), 'stroke-width': 2.5, 'stroke-linecap': 'round' }) : el('rect', { x, y: top + 1, width: 11, height: 11, rx: 3, fill: color(i) }));
      add(label(x + 19, top + 11, t, c.ink));
      x += w;
    });
    top += 36;
  }
  // the scale
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < n; i++) {
    if (stacked) { let p = 0, m = 0; for (const s of S) { const v = s.vals[i] || 0; if (v > 0) p += v; else m += v; } lo = Math.min(lo, m); hi = Math.max(hi, p); }
    else for (const s of S) if (s.vals[i] != null) { lo = Math.min(lo, s.vals[i]); hi = Math.max(hi, s.vals[i]); }
  }
  if (!Number.isFinite(lo)) lo = hi = 0;
  if (!line || lo > 0 && lo < hi * 0.6 || lo === hi) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); } // bars always start at zero
  const tk = ticks(lo, hi); lo = tk[0]; hi = tk.at(-1);
  const foot = d.note ? 26 : 0, slots = [];

  if (flat) {
    const thick = many ? Math.max(5, Math.min(14, Math.floor(60 / S.length))) : 16, band = many ? S.length * (thick + 2) + 12 : 26;
    const left = Math.min(W * 0.36, Math.max(...d.cats.map(t => width(t)), 20)) + 24, tips = !many && n <= 60, right = tips ? Math.max(...S[0].vals.map(v => v == null ? 0 : width(fmt(v)))) + 16 : 20;
    const x = v => left + (v - lo) / (hi - lo) * (W - left - right - (tips && lo < 0 ? right : 0)) + (tips && lo < 0 ? right : 0);
    H = top + n * band + 30 + foot;
    for (const t of tk) { add(el('path', { d: `M${x(t)} ${top}v${n * band}`, stroke: t === 0 ? c.soft : c.grid, 'stroke-width': 1 })); add(label(x(t), top + n * band + 18, tick(t), c.soft, { anchor: 'middle' })); }
    d.cats.forEach((t, i) => {
      const y = top + i * band, used = many ? S.length * (thick + 2) - 2 : thick;
      add(label(left - 9, y + band / 2 + 4, fit(t, left - 24), c.ink, { anchor: 'end' }));
      S.forEach((s, k) => {
        const v = s.vals[i]; if (v == null) return;
        const a = x(0), b = x(v), yy = y + (band - used) / 2 + k * (thick + 2);
        add(el('path', { d: bar(Math.min(a, b), yy, Math.abs(b - a), thick, v < 0 ? 'left' : 'right'), fill: color(k), 'data-cat': i }));
        if (tips) add(label(v < 0 ? b - 6 : b + 6, yy + thick / 2 + 4, fmt(v), c.soft, { anchor: v < 0 ? 'end' : 'start' }));
      });
      slots.push({ x: 0, y, w: W, h: band, at: W / 2 });
    });
  } else {
    const left = Math.max(...tk.map(t => width(tick(t)))) + 26, right = 22, base = H - foot - 32, room = W - left - right;
    const caps = !many && n <= 16 && !line; if (caps || line) top += 10;
    const y = v => base - (v - lo) / (hi - lo) * (base - top), band = room / Math.max(n, 1);
    const times = line && n > 1 ? d.cats.map(time) : [], real = times.length && times.every(t => t != null) && times.every((t, i) => !i || t > times[i - 1]);
    const mid = i => real ? left + 8 + (times[i] - times[0]) / (times.at(-1) - times[0]) * (room - 16) : left + band * (i + 0.5);
    for (const t of tk) { add(el('path', { d: `M${left} ${y(t)}H${W - right}`, stroke: t === 0 ? c.soft : c.grid, 'stroke-width': 1 })); add(label(left - 9, y(t) + 4, tick(t), c.soft, { anchor: 'end' })); }
    // category names: all when they fit, else every second, third …
    const names = d.cats.map(t => fit(t, Math.max(band - 6, 130))), widest = Math.max(...names.map(t => width(t)), 10);
    const step = Math.max(1, Math.ceil((widest + 10) / Math.max(real ? (mid(n - 1) - mid(0)) / (n - 1) : band, 0.01))); // evenly: all of them, or every second, third …
    let last = -1e9;
    names.forEach((t, i) => {
      const w = width(t), at = Math.max(left - 10 + w / 2, Math.min(W - 4 - w / 2, mid(i)));
      if (i % step || at - w / 2 < last + 4) return;
      last = at + w / 2;
      add(label(at, base + 19, t, c.soft, { anchor: 'middle' }));
    });
    if (line) {
      add(el('path', { d: `M0 ${top}V${base}`, stroke: c.soft, 'stroke-width': 1, 'data-cross': 1, visibility: 'hidden' }));
      S.forEach((s, k) => {
        let p = '', open = false;
        s.vals.forEach((v, i) => { if (v == null) { open = false; return; } p += `${open ? 'L' : 'M'}${mid(i).toFixed(1)} ${y(v).toFixed(1)}`; open = true; });
        add(el('path', { d: p, fill: 'none', stroke: color(k), 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
      });
      S.forEach((s, k) => s.vals.forEach((v, i) => {
        if (v == null) return;
        const alone = s.vals[i - 1] == null && s.vals[i + 1] == null; // a single point has no line to show it
        add(el('circle', { cx: mid(i), cy: y(v), r: 4, fill: color(k), stroke: c.bg, 'stroke-width': 2, 'data-dot': i, visibility: n <= 20 || alone ? null : 'hidden', 'data-keep': n <= 20 || alone ? 1 : null }));
      }));
      if (!many) { const i = S[0].vals.findLastIndex(v => v != null); if (i >= 0) add(label(Math.min(mid(i), W - 8), y(S[0].vals[i]) - 11, fmt(S[0].vals[i]), c.ink, { anchor: 'end', weight: 600 })); }
      const edge = i => i <= 0 ? left - 20 : i >= n ? W : (mid(i - 1) + mid(i)) / 2;
      for (let i = 0; i < n; i++) slots.push({ x: edge(i), y: top, w: edge(i + 1) - edge(i), h: base - top, at: mid(i) });
    } else {
      const per = stacked ? 1 : S.length, gap = per > 1 ? 2 : 0, w = Math.max(1, Math.min(24, (band * 0.8 - gap * (per - 1)) / per)), all = w * per + gap * (per - 1);
      for (let i = 0; i < n; i++) {
        const x0 = mid(i) - all / 2;
        let up = 0, down = 0;
        const lastUp = stacked ? S.findLastIndex(s => s.vals[i] > 0) : -1, lastDown = stacked ? S.findLastIndex(s => s.vals[i] < 0) : -1;
        S.forEach((s, k) => {
          const v = s.vals[i]; if (v == null) return;
          const from = stacked ? (v < 0 ? down : up) : 0, a = y(from), b = y(from + v), h0 = Math.abs(a - b), cut = stacked && from !== 0 && h0 > 3 ? 2 : 0; // 2px of air between parts
          if (stacked) { if (v < 0) down += v; else up += v; }
          const end = stacked ? (k === lastUp ? 'up' : k === lastDown ? 'down' : null) : v < 0 ? 'down' : 'up';
          add(el('path', { d: bar(x0 + (stacked ? 0 : k * (w + gap)), v < 0 ? a + cut : b, w, h0 - cut, end), fill: color(k), 'data-cat': i }));
          if (caps && width(fmt(v)) <= band - 4) add(label(mid(i), v < 0 ? b + 15 : b - 6, fmt(v), c.soft, { anchor: 'middle' }));
        });
        slots.push({ x: left + band * i, y: top, w: band, h: base - top, at: mid(i) });
      }
    }
  }
  if (d.note) add(label(16, H - 10, fit(d.note, W - 32, 11), c.soft, { size: 11 }));
  const svg = el('svg', { xmlns: NS, width: W, height: H, viewBox: `0 0 ${W} ${H}` });
  svg.append(el('rect', { width: W, height: H, fill: c.bg }), ...g);
  return { svg, slots, line };
}

/** A table as a picture: [[text]] with the header first; right[i] is true for number columns. */
export function drawTable(rows, right, c, { title, note, bold = 0 }) {
  const size = 13, line = 27, cols = rows[0].length, widths = Array.from({ length: cols }, (_, i) => Math.min(260, Math.max(...rows.map((r, k) => width(r[i], size, k ? 400 : 600)))) + 24);
  const W = Math.max(widths.reduce((a, b) => a + b, 0), Math.min(420, width(title, 17, 700))) + 32, top = 48, H = top + rows.length * line + (note ? 34 : 16), g = [];
  g.push(label(16, 30, fit(title, W - 32, 17, 700), c.ink, { size: 17, weight: 700 }), el('rect', { x: 16, y: top, width: W - 32, height: line, fill: c.head }));
  rows.forEach((r, k) => {
    let x = 16;
    const y = top + k * line, strong = !k || k >= rows.length - bold ? 600 : null;
    r.forEach((t, i) => { g.push(label(right[i] ? x + widths[i] - 12 : x + 12, y + 18, fit(t, widths[i] - 22, size, strong || 400), c.ink, { size, weight: strong, anchor: right[i] ? 'end' : null })); x += widths[i]; });
    g.push(el('path', { d: `M16 ${y + line}H${W - 16}`, stroke: c.grid, 'stroke-width': 1 }));
  });
  if (note) g.push(label(16, H - 12, fit(note, W - 32, 11), c.soft, { size: 11 }));
  const svg = el('svg', { xmlns: NS, width: W, height: H, viewBox: `0 0 ${W} ${H}` });
  svg.append(el('rect', { width: W, height: H, fill: c.bg }), ...g);
  return svg;
}

/** The SVG as a PNG blob, at twice the size so that it stays sharp in slides. */
export async function png(svg, scale = 2) {
  const w = +svg.getAttribute('width'), h = +svg.getAttribute('height'), img = new Image();
  scale = Math.min(scale, 16000 / w, 16000 / h);
  const loaded = new Promise((ok, no) => { img.onload = ok; img.onerror = () => no(new Error("The picture couldn't be made.")); }); // decode() would wait while the tab is hidden
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(svg));
  await loaded;
  const cv = document.createElement('canvas'); cv.width = Math.round(w * scale); cv.height = Math.round(h * scale);
  cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
  return new Promise((ok, no) => cv.toBlob(b => b ? ok(b) : no(new Error("The picture couldn't be made.")), 'image/png'));
}
