// Result grid. Only the rows and columns on screen exist in the page; the rest is fetched as you scroll.
import { h, api, toast, menu, num, ask, clip } from './lib.js';
import { live } from './state.js';
import { quote as ident } from './sql.js';

const RH = 25, CHUNK = 200, GUTTER = 58, KEEP = 60;
const MAX_H = 12e6; // browsers cap element height, so very long results scroll proportionally
const COPY_MAX = 50000, COPY_CHARS = 20e6; // more text than this can freeze the browser
const numeric = t => /^(tinyint|smallint|integer|bigint|double|real|decimal)/.test(t || '');
const text = v => v === null || v === undefined ? '' : String(v);

const quote = v => { const t = text(v); return /[\t\r\n"]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t; };
const tsv = r => r.map(quote).join('\t');

/** Copies a result with its headings, sorted and filtered as shown, up to `max` rows. */
export async function copyRun(run, max) {
  const { sort = null, desc = false, find = '' } = run.ui || {}, lines = [tsv(run.columns.map(c => c.name))];
  let total = run.nrows, size = lines[0].length, n = 0, full = false;
  while (n < Math.min(max, total) && !full) {
    const got = await api('run/rows', { id: run.id, start: n, count: Math.min(1000, max - n), sort, desc, find });
    total = got.total;
    if (!got.rows.length) break;
    for (const r of got.rows) {
      const l = tsv(r);
      if (n && size + l.length > COPY_CHARS) { full = true; break; }
      lines.push(l); size += l.length + 1; n++;
    }
  }
  await clip(lines.join('\n'));
  return { n, total, full };
}

export function makeGrid(run, ui, onSort) {
  const el = h('div', { id: 'grid', tabIndex: 0, role: 'grid', 'aria-label': 'Result rows' });
  const head = h('div', { class: 'ghead' }), body = h('div', { style: 'position:relative' });
  const foot = h('div', { id: 'gfoot' });
  el.append(head, body);
  ui.sort ??= null; ui.desc ??= false; ui.find ??= '';
  let total = ui.find ? 0 : run.nrows, chunks = new Map(), pending = new Set(), gen = 0, first = 0, raf = 0, left = [], loading = false, dead = false;
  const cols = run.columns;

  const guess = () => {
    const rows = chunks.get(0) || [];
    ui.widths = cols.map((c, i) => {
      let n = Math.max(c.name.length * 1.05 + 1, Math.min(c.type.length, 16) * 0.85);
      for (const r of rows.slice(0, 60)) n = Math.max(n, Math.min(text(r[i]).length, 48));
      return Math.round(Math.min(380, Math.max(64, n * 7.6 + 20)));
    });
    ui.guessed = rows.length > 0;
  };
  const place = () => { left = [0]; ui.widths.forEach(w => left.push(left[left.length - 1] + w)); };
  if (!ui.widths) guess();
  place();

  const scaled = () => total * RH > MAX_H;
  const viewH = () => Math.max(RH, el.clientHeight - head.offsetHeight);

  function drawHead() {
    head.replaceChildren(h('div', { class: 'gn' }), ...cols.map((c, i) => {
      const grip = h('span', { class: 'rs', onmousedown: e => resize(e, i), onclick: e => e.stopPropagation(), ondblclick: e => { e.stopPropagation(); } });
      const arrow = ui.sort === i ? (ui.desc ? ' ↓' : ' ↑') : '';
      return h('div', { class: 'gh', role: 'columnheader', style: `width:${ui.widths[i]}px`, title: `${c.name}\n${c.type}\nClick to sort`,
        onclick: () => sort(i), oncontextmenu: e => { e.preventDefault(); if (!whole(i)) ui.sel = { r0: 0, c0: i, r1: total - 1, c1: i }; draw(); cellMenu(e); } },
      h('b', {}, c.name + arrow), h('small', {}, c.type), grip);
    }));
  }
  function resize(e, i) {
    e.preventDefault(); e.stopPropagation();
    const x = e.clientX, w = ui.widths[i];
    const move = m => { ui.widths[i] = Math.max(40, w + m.clientX - x); place(); drawHead(); draw(); };
    const up = () => { removeEventListener('mousemove', move); removeEventListener('mouseup', up); };
    addEventListener('mousemove', move); addEventListener('mouseup', up);
  }
  function reset() { gen++; chunks = new Map(); pending = new Set(); loading = true; ui.sel = null; }
  function sort(i) {
    if (live(run)) return toast('Sorting is available once the query finishes.');
    if (ui.sort !== i) { ui.sort = i; ui.desc = false; } else if (!ui.desc) ui.desc = true; else ui.sort = null;
    reset(); drawHead(); el.scrollTop = 0; draw(); onSort?.();
  }

  const fetchRows = (start, count) => api('run/rows', { id: run.id, start, count, sort: ui.sort, desc: ui.desc, find: ui.find });
  async function load(k) {
    if (pending.has(k)) return;
    pending.add(k);
    const g = gen;
    try {
      const r = await fetchRows(k * CHUNK, CHUNK);
      if (g !== gen || dead) return;
      total = r.total; loading = false;
      chunks.delete(k); chunks.set(k, r.rows);
      if (chunks.size > KEEP) { const old = [...chunks.keys()].find(x => Math.abs(x - k) > 3); if (old !== undefined) chunks.delete(old); }
      pending.delete(k);
      if (k === 0 && !ui.guessed && r.rows.length) { guess(); place(); drawHead(); }
      draw();
    } catch (e) {
      if (g === gen && !dead) { loading = false; toast(e.message, true); } // stays pending, so a failing server isn't hammered
    }
  }
  const row = i => chunks.get(Math.floor(i / CHUNK))?.[i % CHUNK];

  function draw() { if (!raf) raf = requestAnimationFrame(paint); }
  function paint() {
    raf = 0;
    if (dead || !el.isConnected) return;
    const vh = viewH(), H = Math.min(total * RH, MAX_H), st = el.scrollTop, width = GUTTER + left[cols.length];
    body.style.height = H + 'px'; body.style.width = width + 'px';
    const fit = Math.floor(vh / RH);
    let from, to;
    if (scaled()) {
      first = Math.min(total - fit, Math.max(0, Math.round(st / (H - vh) * (total - fit))));
      from = first; to = Math.min(total, first + fit);
    } else {
      first = Math.floor(st / RH);
      from = Math.max(0, first - 4); to = Math.min(total, first + fit + 6);
    }
    const y = i => scaled() ? st + (i - first) * RH : i * RH;
    const x0 = el.scrollLeft, x1 = x0 + el.clientWidth;
    let c0 = 0; while (c0 < cols.length - 1 && left[c0 + 1] < x0) c0++;
    let c1 = c0; while (c1 < cols.length && left[c1] < x1) c1++;
    const s = ui.sel && box();
    const out = [];
    for (let i = from; i < to; i++) {
      const r = row(i), line = h('div', { class: 'gr', style: `top:${y(i)}px;width:${width}px` }, h('div', { class: 'gn' }, num(i + 1)));
      if (c0) line.append(h('div', { style: `flex:none;width:${left[c0]}px` }));
      for (let c = c0; c < c1; c++) {
        const v = r?.[c], sel = s && i >= s.r0 && i <= s.r1 && c >= s.c0 && c <= s.c1;
        const d = document.createElement('div');
        d.className = 'gc' + (numeric(cols[c].type) ? ' n' : '') + (r && v === null ? ' null' : '') + (sel ? ' s' : '');
        d.style.width = ui.widths[c] + 'px';
        d.textContent = !r ? '' : v === null ? 'null' : text(v).slice(0, 300).replace(/[\r\n\t]+/g, ' ');
        line.append(d);
      }
      out.push(line);
    }
    body.replaceChildren(...out);
    for (let k = Math.floor(from / CHUNK); k <= Math.floor(Math.max(from, to - 1) / CHUNK); k++) {
      const have = chunks.get(k);
      if (!have || (have.length < CHUNK && k * CHUNK + have.length < total)) if (total || loading) load(k);
    }
    if (loading && !total) load(0);
    drawFoot(s);
    ui.top = el.scrollTop; ui.left = el.scrollLeft;
  }

  function drawFoot(s) {
    const parts = [h('span', {}, loading ? 'Loading…' : ui.find ? `${num(total)} of ${num(run.nrows)} rows match` : `${num(total)} rows`), h('span', {}, `${cols.length} columns`)];
    if (s && total && (s.r1 > s.r0 || s.c1 > s.c0)) {
      parts.push(h('span', {}, `${num((s.r1 - s.r0 + 1) * (s.c1 - s.c0 + 1))} cells selected`));
      if (s.c0 === s.c1 && numeric(cols[s.c0].type) && s.r1 - s.r0 < 5000) {
        let sum = 0, n = 0, ok = true;
        for (let i = s.r0; i <= s.r1 && ok; i++) {
          const r = row(i), v = r?.[s.c0];
          if (!r) ok = false; else if (v !== null) { const x = Number(v); if (!Number.isFinite(x) || Math.abs(x) > Number.MAX_SAFE_INTEGER) ok = false; else { sum += x; n++; } }
        }
        const f = x => x.toLocaleString('en-IN', { maximumFractionDigits: 4 });
        if (ok && n) parts.push(h('span', {}, `Sum ${f(sum)}`), h('span', {}, `Average ${f(sum / n)}`));
      }
    }
    foot.replaceChildren(...parts);
  }

  // --- selection
  const box = () => { const s = ui.sel; return { r0: Math.min(s.r0, s.r1), r1: Math.max(s.r0, s.r1), c0: Math.min(s.c0, s.c1), c1: Math.max(s.c0, s.c1) }; };
  function at(e) {
    const b = el.getBoundingClientRect(), yy = e.clientY - b.top - head.offsetHeight, xx = e.clientX - b.left;
    const r = scaled() ? first + Math.floor(yy / RH) : Math.floor((yy + el.scrollTop) / RH);
    let c = 0; while (c < cols.length - 1 && left[c + 1] <= xx - GUTTER + el.scrollLeft) c++;
    return { r: Math.max(0, Math.min(total - 1, r)), c, gutter: xx < GUTTER, below: r >= total };
  }
  body.addEventListener('mousedown', e => {
    if (e.button || !total) return;
    const p = at(e);
    if (p.below) return;
    const last = cols.length - 1;
    if (e.shiftKey && ui.sel) { ui.sel.r1 = p.r; ui.sel.c1 = p.gutter ? last : p.c; } else ui.sel = p.gutter ? { r0: p.r, c0: 0, r1: p.r, c1: last } : { r0: p.r, c0: p.c, r1: p.r, c1: p.c };
    draw();
    const move = m => {
      const b = el.getBoundingClientRect(), q = at(m);
      if (m.clientY > b.bottom - 10) el.scrollTop += RH; else if (m.clientY < b.top + head.offsetHeight) el.scrollTop -= RH;
      if (!ui.sel) return;
      ui.sel.r1 = q.r; if (!p.gutter) ui.sel.c1 = q.c;
      draw();
    };
    const up = () => { removeEventListener('mousemove', move); removeEventListener('mouseup', up); };
    addEventListener('mousemove', move); addEventListener('mouseup', up);
  });
  body.addEventListener('dblclick', e => { const p = at(e); if (!p.gutter && !p.below) view(p.r, p.c); });
  body.addEventListener('contextmenu', e => {
    e.preventDefault();
    const p = at(e), s = ui.sel && box();
    if (p.below) return;
    if (!s || p.r < s.r0 || p.r > s.r1 || p.c < s.c0 || p.c > s.c1) ui.sel = { r0: p.r, c0: p.c, r1: p.r, c1: p.c };
    draw(); cellMenu(e);
  });
  /** Is column i part of whole selected columns, as after Ctrl+A? */
  const whole = i => { const s = ui.sel && box(); return s && s.r0 <= 0 && s.r1 >= total - 1 && i >= s.c0 && i <= s.c1; };
  const cellMenu = e => {
    const s = box(), names = ['Copy header only', copyNames];
    menu({ getBoundingClientRect: () => ({ left: e.clientX, top: e.clientY, bottom: e.clientY }) }, !total ? [names] : [
      ['Copy', () => copySel(false)], ['Copy with headers', () => copySel(true)], names,
      ...(s.c0 === s.c1 ? [['Copy as IN(...) list', copyIn]] : []),
      ...(s.r0 === s.r1 && s.c0 === s.c1 ? [['View value', () => view(s.r0, s.c0)]] : []),
    ]);
  };
  async function selected() {
    const s = box(), end = Math.min(s.r1, s.r0 + COPY_MAX - 1), out = [];
    let size = 0, full = false;
    const add = r => { const x = r.slice(s.c0, s.c1 + 1); size += x.reduce((n, v) => n + text(v).length + 1, 0); if (out.length && size > COPY_CHARS) full = true; else out.push(x); };
    for (let i = s.r0; i <= end && !full;) {
      const r = row(i);
      if (r) { add(r); i++; continue; }
      const got = (await fetchRows(i, Math.min(1000, end - i + 1))).rows;
      if (!got.length) break;
      for (const x of got) if (!full) add(x);
      i += got.length;
    }
    return { s, rows: out, cut: full || end < s.r1 };
  }
  const put = async (t, n, cut) => { await clip(t); toast(cut ? `Copied the first ${num(n)} rows. Use Download for the rest.` : `Copied ${num(n)} ${n === 1 ? 'row' : 'rows'}`); };
  const guard = f => async (...a) => { try { await f(...a); } catch (e) { toast(e.message || "Couldn't copy.", true); } };
  const copySel = guard(async headers => {
    if (!ui.sel || !total) return;
    const { s, rows, cut } = await selected();
    const one = rows.length === 1 && s.c0 === s.c1 && !headers;
    const lines = one ? [text(rows[0][0])] : rows.map(tsv);
    if (headers) lines.unshift(tsv(cols.slice(s.c0, s.c1 + 1).map(c => c.name)));
    await put(lines.join('\n'), rows.length, cut);
  });
  const copyNames = guard(async () => {
    const s = box(), l = cols.slice(s.c0, s.c1 + 1).map(c => ident(c.name));
    await clip(l.join(', ')); toast(l.length === 1 ? `Copied ${l[0]}` : `Copied ${num(l.length)} column names`);
  });
  const copyIn = guard(async () => {
    const { s, rows, cut } = await selected();
    const vals = [...new Set(rows.map(r => r[0]).filter(v => v !== null).map(v => numeric(cols[s.c0].type) ? text(v) : `'${text(v).replace(/'/g, "''")}'`))];
    await put(`IN(${vals.join(', ')})`, rows.length, cut);
  });
  const view = guard(async (r, c) => {
    const rw = row(r) || (await fetchRows(r, 1)).rows[0];
    let t = rw[c] === null ? 'null' : text(rw[c]);
    if (/^\s*[[{]/.test(t)) try { // only re-indent when no long number would lose digits
      if (!/\d{16,}/.test(t)) t = JSON.stringify(JSON.parse(t), null, 2);
    } catch { /* not JSON */ }
    if (await ask(cols[c].name, h('pre', { class: 'cellview' }, t), [['Copy', 'copy'], ['Close', null, 'primary']])) { await clip(t); toast('Copied'); }
  });

  el.addEventListener('keydown', e => {
    const ctrl = e.ctrlKey || e.metaKey, last = cols.length - 1;
    if (!total && !(ctrl && e.code === 'KeyA')) return;
    if (ctrl && e.code === 'KeyA') { ui.sel = { r0: 0, c0: 0, r1: total - 1, c1: last }; e.preventDefault(); return draw(); }
    if (ctrl && e.code === 'KeyC') { e.preventDefault(); return copySel(false); }
    const s = ui.sel || (ui.sel = { r0: 0, c0: 0, r1: 0, c1: 0 }), pg = Math.max(1, Math.floor(viewH() / RH) - 1);
    let { r1: r, c1: c } = s;
    if (e.key === 'Enter' && !ctrl) { e.preventDefault(); return view(r, c); }
    const step = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1], PageUp: [-pg, 0], PageDown: [pg, 0] }[e.key];
    if (step) { r += step[0]; c += step[1]; } else if (e.key === 'Home') ctrl ? r = 0 : c = 0; else if (e.key === 'End') ctrl ? r = total - 1 : c = last; else return;
    if (e.altKey) return;
    e.preventDefault();
    r = Math.max(0, Math.min(total - 1, r)); c = Math.max(0, Math.min(last, c));
    Object.assign(s, e.shiftKey ? { r1: r, c1: c } : { r0: r, c0: c, r1: r, c1: c });
    const vh = viewH();
    if (scaled()) { const fit = Math.floor(vh / RH); if (r < first || r >= first + fit) el.scrollTop = Math.max(0, r - (step?.[0] > 0 ? fit - 1 : 0)) / (total - fit) * (MAX_H - vh); }
    else if (r * RH < el.scrollTop) el.scrollTop = r * RH;
    else if ((r + 1) * RH > el.scrollTop + vh) el.scrollTop = (r + 1) * RH - vh;
    if (left[c] < el.scrollLeft) el.scrollLeft = left[c]; else if (left[c + 1] + GUTTER > el.scrollLeft + el.clientWidth) el.scrollLeft = left[c + 1] + GUTTER - el.clientWidth;
    draw();
  });
  el.addEventListener('scroll', draw, { passive: true });
  const ro = new ResizeObserver(draw);
  ro.observe(el);
  if (ui.find) loading = true;
  drawHead();

  return {
    el, foot,
    mounted() { // sizes are only known once the grid is on the page
      body.style.height = Math.min((ui.find ? ui.total || 0 : total) * RH, MAX_H) + 'px'; body.style.width = GUTTER + left[cols.length] + 'px';
      el.scrollTop = ui.top || 0; el.scrollLeft = ui.left || 0; draw();
    },
    grow() { if (!ui.find && ui.sort === null && run.nrows > total) { total = run.nrows; draw(); } },
    find(q) { ui.find = q; total = q ? 0 : run.nrows; reset(); el.scrollTop = 0; draw(); },
    dispose() { ui.total = total; dead = true; ro.disconnect(); },
  };
}
