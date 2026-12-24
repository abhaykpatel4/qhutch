// Pivot and chart window for a fetched result. The server does the sums; this shows them and saves CSV and PNG.
import { h, api, num, clip, debounce } from './lib.js';
import { app, live, tab } from './state.js';
import { draw, drawTable, png, compact, time, THEMES, MAX_SERIES } from './chart.js';

const AGG = { sum: 'Sum', avg: 'Average', count: 'Count of rows', filled: 'Count of values', distinct: 'Different values', min: 'Lowest', max: 'Highest' };
const BY = [['', 'As it is'], ['day', 'By day'], ['week', 'By week'], ['month', 'By month'], ['quarter', 'By quarter'], ['year', 'By year']];
const KINDS = [['auto', 'Best fit'], ['column', 'Columns'], ['stacked', 'Stacked columns'], ['bar', 'Bars'], ['line', 'Lines'], ['pie', 'Pie']];
const SHOWN = 500, isNum = t => /^(tinyint|smallint|integer|bigint|double|real|decimal)/.test(t), isDate = c => /^(date|timestamp)/.test(c.type) || (/^(var)?char/.test(c.type) && /(^|_)(dt|date|day|time|ts)(_|$)/i.test(c.name));
const isId = n => /(^|_)(id|no|number|code|pin|pincode|mobile|phone)$/i.test(n);
const name = v => v == null ? '(empty)' : v === '' ? '(blank)' : v;

/** Exact text of a number with separators; averages to at most 4 decimals. */
function pretty(t) {
  if (t == null) return '';
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(t);
  if (!m) return t;
  const f = m[3]?.length > 4 ? (+('0.' + m[3])).toFixed(4) : m[3] ? '0.' + m[3] : '0';
  return m[1] + (BigInt(m[2]) + (f[0] === '1' ? 1n : 0n)).toLocaleString('en-IN') + (m[3] ? f.slice(1) : '');
}

/** A sensible first view: by date or the first text column, with the first real amount summed. */
function guess(cols) {
  const date = cols.findIndex(isDate), text = cols.findIndex(c => !isNum(c.type) && !isId(c.name)), amount = cols.findIndex((c, i) => isNum(c.type) && !isId(c.name) && i !== date);
  const row = date >= 0 ? date : text >= 0 ? text : 0;
  return { rows: [{ col: row, by: date >= 0 && /^timestamp/.test(cols[row].type) ? 'day' : '' }], cols: [], values: [amount >= 0 && amount !== row ? { agg: 'sum', col: amount } : { agg: 'count' }], sort: '', as: '', view: 'table', kind: 'auto', show: 0, title: '' };
}
/** The last set-up of this tab, when its columns are still in the result. */
function restore(t, cols) {
  const at = f => f.agg === 'count' ? f : { ...f, col: cols.findIndex(c => c.name === f.name) }, p = t.pivot;
  if (!p) return guess(cols);
  const s = { ...p, rows: p.rows.map(at), cols: p.cols.map(at), values: p.values.map(at) };
  return [...s.rows, ...s.cols, ...s.values].some(f => f.col === -1 || (['sum', 'avg'].includes(f.agg) && !isNum(cols[f.col].type))) ? guess(cols) : s;
}

export function openPivot(r, title) {
  const t = tab();
  let cols = r.columns, s = restore(t, cols), data = null, turn = 0, shown = null;
  const side = h('div', { class: 'pv-side' }), main = h('div', { class: 'pv-main' }), note = h('div', { class: 'note', hidden: true }), state = h('p', { class: 'pv-state soft', role: 'status' });
  const views = h('div', { role: 'tablist', class: 'pv-tabs' }), tools = h('div', { class: 'pv-tools' }), heading = h('input', { class: 'pv-title', 'aria-label': 'Title', spellcheck: false, oninput: () => { s.title = heading.value; keep(); } });
  const d = h('dialog', { class: 'wide pv', 'aria-label': 'Pivot and chart' }, h('div', { class: 'dhead' }, h('h2', {}, 'Pivot and chart'), views, h('button', { class: 'plain', onclick: () => end() }, 'Close')),
    note, h('div', { class: 'pv-body' }, side, h('div', { class: 'pv-right' }, h('div', { class: 'pv-bar' }, heading, tools), main, state)));
  const size = new ResizeObserver(debounce(() => { if (s.view === 'chart' && data) paint(); }, 80));
  const end = () => { size.disconnect(); turn++; d.close(); d.remove(); }; // the close event can arrive late
  d.addEventListener('close', end);
  document.body.append(d); d.showModal(); size.observe(main);
  const say = (x, bad) => { state.textContent = x || ''; state.className = 'pv-state ' + (bad ? 'bad' : 'soft'); };
  const keep = () => { const on = f => f.agg === 'count' ? f : { ...f, name: cols[f.col].name }; t.pivot = { ...s, rows: s.rows.map(on), cols: s.cols.map(on), values: s.values.map(on) }; };

  // --- words
  const field = f => cols[f.col].name + (f.by ? ` (${f.by})` : ''), value = v => v.agg === 'count' ? 'Count of rows' : `${AGG[v.agg]} of ${cols[v.col].name}`;
  const words = () => value(s.values[s.view === 'chart' ? s.show : 0]) + (s.view !== 'chart' && s.values.length > 1 ? ` and ${s.values.length - 1} more` : '') + (s.rows.length ? ' by ' + s.rows.map(field).join(', ') : '') + (s.cols.length ? ', split by ' + field(s.cols[0]) : '');
  const caption = () => s.title.trim() || words();

  // --- choices on the left
  const select = (label, opts, val, on) => h('select', { 'aria-label': label, onchange: e => on(e.target.value) }, opts.map(([v, l]) => h('option', { value: v, selected: String(v) === String(val) }, l)));
  const names = () => cols.map((c, i) => [i, c.name]);
  function choices() {
    const group = (key, label, max, hint) => {
      const list = s[key];
      return h('section', {}, h('h3', {}, label), list.map((f, i) => h('div', { class: 'pv-f' }, select(`${label} ${i + 1}`, names(), f.col, v => { f.col = +v; f.by = /^timestamp/.test(cols[f.col].type) ? 'day' : ''; change(); }),
        h('button', { class: 'pv-x', 'aria-label': `Remove ${cols[f.col].name}`, title: 'Remove', onclick: () => { list.splice(i, 1); change(); } }, '×'),
        isDate(cols[f.col]) ? select(`Group ${cols[f.col].name}`, BY, f.by, v => { f.by = v; change(); }) : null)),
        list.length < max ? h('button', { class: 'link', onclick: () => { const used = new Set([...s.rows, ...s.cols].map(f => f.col)); const free = cols.findIndex((c, i) => !used.has(i) && !isNum(c.type)); list.push({ col: free >= 0 ? free : Math.max(0, cols.findIndex((c, i) => !used.has(i))), by: '' }); change(); } }, list.length ? 'Add another' : hint) : null);
    };
    side.replaceChildren(group('rows', 'Rows', 3, 'Add a row field'), group('cols', 'Columns', 1, 'Split by a column'),
      h('section', {}, h('h3', {}, 'Values'), s.values.map((v, i) => h('div', { class: 'pv-f' },
        select(`Value ${i + 1}`, Object.entries(AGG), v.agg, a => {
          v.agg = a;
          if (a === 'count') delete v.col;
          else if (v.col == null || (['sum', 'avg'].includes(a) && !isNum(cols[v.col].type))) v.col = Math.max(0, cols.findIndex(c => isNum(c.type) || !['sum', 'avg'].includes(a)));
          change();
        }), s.values.length > 1 ? h('button', { class: 'pv-x', 'aria-label': `Remove value ${i + 1}`, title: 'Remove', onclick: () => { s.values.splice(i, 1); s.show = 0; change(); } }, '×') : null,
        v.agg === 'count' ? null : select(`Column of value ${i + 1}`, names().filter(([c]) => isNum(cols[c].type) || !['sum', 'avg'].includes(v.agg)), v.col, c => { v.col = +c; change(); }))),
        s.values.length < 6 ? h('button', { class: 'link', onclick: () => { const used = new Set(s.values.map(v => v.col)); const c = cols.findIndex((x, i) => isNum(x.type) && !isId(x.name) && !used.has(i)); s.values.push(c >= 0 ? { agg: 'sum', col: c } : { agg: 'count' }); change(); } }, 'Add another') : null),
      h('section', {}, h('h3', {}, 'Order'), select('Order', [['', s.rows.length ? `${field(s.rows[0])}, first to last` : 'As it is'], ['down', `${value(s.values[0])}, largest first`], ['up', `${value(s.values[0])}, smallest first`]], s.sort, v => { s.sort = v; keep(); paint(); })),
      h('section', {}, h('h3', {}, 'Show as'), select('Show as', [['', 'The numbers'], ['col', '% of each column'], ['row', '% of each row'], ['all', '% of everything']], s.as, v => { s.as = v; keep(); paint(); }), s.as && s.values.some(v => !adds(v)) ? h('small', { class: 'soft' }, 'Only for sums and counts of rows or values.') : null));
    views.replaceChildren(...[['table', 'Table'], ['chart', 'Chart']].map(([v, l]) => h('button', { role: 'tab', 'aria-selected': String(s.view === v), onclick: () => { s.view = v; keep(); choices(); paint(); } }, l)));
    heading.placeholder = words(); heading.value = s.title;
    tools.replaceChildren(...[
      s.view === 'chart' && s.values.length > 1 ? select('Value in the chart', s.values.map((v, i) => [i, value(v)]), s.show, v => { s.show = +v; heading.placeholder = words(); keep(); paint(); }) : null,
      s.view === 'chart' ? select('Chart type', KINDS, s.kind, v => { s.kind = v; keep(); paint(); }) : h('button', { class: 'plain', title: 'Copy the table, ready to paste into Excel or Sheets', onclick: () => out(async () => { await clip(grid(true).map(r => r.map(x => x.replace(/[\t\r\n]+/g, ' ')).join('\t')).join('\n')); say('Copied.'); }) }, 'Copy'),
      h('button', { class: 'plain', onclick: () => out(csv) }, 'Save CSV'), h('button', { class: 'plain', onclick: () => out(picture) }, 'Save PNG')].filter(Boolean));
  }
  const change = () => { s.show = Math.min(s.show, s.values.length - 1); keep(); choices(); load(); };

  // --- numbers
  async function load() {
    const me = ++turn;
    main.classList.add('busy'); say('Adding up…');
    try {
      const x = await api('run/pivot', { id: r.id, rows: s.rows, cols: s.cols, values: s.values });
      if (me !== turn) return;
      data = { ...x, rows: x.rows.map(q => ({ ...q, total: q.total || q.cells[0] })) };
      note.hidden = !x.capped;
      note.replaceChildren(`Only the first ${num(x.n)} rows were fetched, so these totals are not complete.`, h('button', { class: 'link', onclick: () => all() }, 'Fetch all rows'));
      paint();
    } catch (e) { if (me === turn) { data = null; shown = null; main.replaceChildren(); say(e.message, true); } } finally { if (me === turn) main.classList.remove('busy'); }
  }
  async function all() {
    note.replaceChildren('Fetching all rows. You can keep looking at the first ones meanwhile.');
    const ids = await app.rerun(r, 0), full = ids && t.runs.find(x => x.id === ids[0]);
    if (!full) { note.replaceChildren("The query couldn't be started. This tab may still be running another one."); return; }
    while (live(full) && d.open) { await new Promise(ok => setTimeout(ok, 300)); if (live(full)) note.textContent = `Fetching all rows: ${num(full.nrows)} so far.`; }
    if (!d.open) return;
    if (full.state !== 'finished') { note.replaceChildren('The query did not finish, so these are still the first rows only.'); return; }
    r = full; cols = r.columns; s = restore(t, cols); choices(); load();
  }
  const adds = v => ['sum', 'count', 'filled'].includes(v.agg);
  const rowsNow = () => { // in the chosen order; rows without a value last
    if (!s.sort) return data.rows;
    const of = q => q.total[0] == null ? null : +q.total[0], way = s.sort === 'down' ? -1 : 1;
    return [...data.rows].sort((a, b) => { const x = of(a), y = of(b); return x == null || y == null || x !== x || y !== y ? (x == null) - (y == null) : way * (x - y); });
  };
  /** One number as shown: the exact text, or its share. where: the row, column and overall totals it belongs to. */
  const share = (t, v, i, row, col) => {
    if (!s.as || !adds(v)) return null;
    const whole = +(s.as === 'row' ? row[i] : s.as === 'col' ? col[i] : (data.grand || data.colTotals[0])[i]);
    return t == null || !whole ? null : +t / whole * 100;
  };
  const cell = (t, v, i, row, col, raw) => s.as && adds(v) ? (x => x == null ? '' : raw ? String(+x.toFixed(4)) : x.toFixed(1) + '%')(share(t, v, i, row, col)) : raw ? t ?? '' : pretty(t);
  const heads = () => { const vs = s.values.map(v => value(v) + (s.as && adds(v) ? ' %' : '')); return [...s.rows.map(field), ...(data.cols.length ? [...data.cols.map(c => name(c[0])), 'Total'].flatMap(c => vs.map(v => vs.length > 1 ? `${c}, ${v}` : c)) : vs)]; };
  /** The whole table as text, header first and totals last. raw: numbers without separators. */
  function grid(raw, limit = Infinity) {
    const line = (key, cells, total, row) => [...key, ...[...cells.map((c, k) => [c, data.colTotals[k]]), ...(data.cols.length ? [[total, data.grand]] : [])].flatMap(([c, col]) => s.values.map((v, i) => cell(c[i], v, i, row, col, raw)))];
    const total = data.grand || data.colTotals[0], out = rowsNow().slice(0, limit).map(q => line(s.rows.length ? q.key.map(name) : [], q.cells, q.total, q.total));
    if (s.rows.length && data.rows.length > 1) out.push(line(s.rows.map((_, i) => i ? '' : 'Total'), data.colTotals, data.grand, total));
    return [heads(), ...out];
  }

  function paint() {
    if (!data) return;
    const keepScroll = main.scrollTop;
    if (!data.rows.length) { shown = null; main.replaceChildren(h('div', { class: 'empty' }, 'The result has no rows.')); say(''); return; }
    if (s.view === 'table') table(); else chart();
    main.scrollTop = keepScroll;
  }
  function table() {
    const g = grid(false, SHOWN), k = s.rows.length, many = data.rows.length > SHOWN, total = k && data.rows.length > 1;
    shown = null;
    main.replaceChildren(h('table', { class: 'sum pv-table' }, h('thead', {}, h('tr', {}, g[0].map((x, i) => h('th', { class: i < k ? '' : 'r', scope: 'col' }, x)))),
      h('tbody', {}, g.slice(1).map((row, n, a) => h('tr', { class: total && n === a.length - 1 ? 'pv-total' : '' }, row.map((x, i) => i < k ? h('th', { scope: 'row' }, x) : h('td', { class: 'r' }, x)))))));
    say(`${num(data.rows.length)} ${data.rows.length === 1 ? 'row' : 'rows'} from ${num(data.n)} fetched.` + (many ? ` The first ${SHOWN} are shown; Save CSV has them all.` : ''));
  }

  // --- chart
  function plan() {
    const i = s.show, v = s.values[i], asShare = s.as && adds(v), pick = (t, row, col) => { const x = asShare ? share(t, v, i, row, col) : t == null ? null : +t; return Number.isFinite(x) ? x : null; };
    let rows = rowsNow(), cats = rows.map(q => s.rows.length ? q.key.map(name).join(' / ') : 'All rows');
    const dates = s.rows.length === 1 && cats.length > 1 && data.rows.filter(q => q.key[0] != null).every(q => time(q.key[0]) != null) && isDate(cols[s.rows[0].col]);
    let kind = s.kind === 'auto' ? (dates ? 'line' : cats.length > 12 || cats.some(c => c.length > 16) ? 'bar' : 'column') : s.kind;
    const notes = [];
    if (kind === 'line' && dates) { rows = data.rows.filter(q => q.key[0] != null); cats = rows.map(q => q.key[0]); if (rows.length < data.rows.length) notes.push('Rows without a date are left out.'); }
    if (kind === 'pie') {
      const all = data.rows.map(q => [s.rows.length ? q.key.map(name).join(' / ') : 'All rows', q.total[i] == null ? 0 : +q.total[i]]), sum = all.reduce((a, x) => a + x[1], 0);
      if (adds(v) && sum > 0 && all.every(x => x[1] >= 0)) {
        const big = all.filter(x => x[1] > 0).sort((a, b) => b[1] - a[1]), rest = big.length > MAX_SERIES ? big.splice(MAX_SERIES - 1) : [], other = rest.length ? `Other (${num(rest.length)})` : null;
        if (rest.length) big.push([other, rest.reduce((a, x) => a + x[1], 0)]);
        if (data.cols.length) notes.push(`Shows the totals, without the split by ${field(s.cols[0])}.`);
        if (data.capped) notes.push(`Based on the first ${num(data.n)} rows only.`);
        return { kind, cats: big.map(x => x[0]), other, series: [{ name: value(v), vals: big.map(x => x[1]) }], notes, fmt: compact, sum, pie: true };
      }
      kind = 'bar'; notes.push(!adds(v) ? 'A pie needs a sum or a count, so these are bars.' : 'A pie can’t show values below zero, so these are bars.');
    }
    const most = kind === 'line' ? 1500 : 60;
    if (rows.length > most) { notes.push(`${s.sort || kind === 'line' ? 'The first' : 'Only the first'} ${most} of ${num(rows.length)} rows are drawn.${s.sort ? '' : ' Choose Order, largest first to see the biggest.'}`); rows = rows.slice(0, most); cats = cats.slice(0, most); }
    let series;
    if (!data.cols.length) series = [{ name: value(v), vals: rows.map(q => pick(q.cells[0][i], q.total, data.colTotals[0])) }];
    else {
      const big = data.cols.map((_, k) => k), size = k => Math.abs(+data.colTotals[k][i] || 0), fold = adds(v), room = data.cols.length > MAX_SERIES ? (fold ? MAX_SERIES - 1 : MAX_SERIES) : MAX_SERIES;
      const top = new Set(big.sort((a, b) => size(b) - size(a)).slice(0, room)); // the largest, kept in column order so a colour stays with its name
      series = data.cols.flatMap((c, k) => top.has(k) ? [{ name: name(c[0]), vals: rows.map(q => pick(q.cells[k][i], q.total, data.colTotals[k])) }] : []);
      if (data.cols.length > MAX_SERIES) {
        const rest = data.cols.map((_, k) => k).filter(k => !top.has(k));
        if (fold && s.as !== 'col') series.push({ name: `Other (${rest.length})`, other: true, vals: rows.map(q => { const x = rest.map(k => pick(q.cells[k][i], q.total, data.colTotals[k])).filter(x => x != null); return x.length ? x.reduce((a, b) => a + b, 0) : null; }) });
        else notes.push(`The ${room} largest of ${data.cols.length} columns are drawn.`);
      }
    }
    if (kind === 'stacked' && !adds(v)) { kind = 'column'; notes.push('Averages, highest, lowest and different values can’t be stacked, so they stand side by side.'); }
    if (data.capped) notes.push(`Based on the first ${num(data.n)} rows only.`);
    return { kind, cats, series, notes, fmt: asShare ? x => x.toFixed(1) + '%' : compact, unit: asShare };
  }
  function chart() {
    const p = plan(), dark = document.documentElement.dataset.mode === 'dark', W = Math.max(360, main.clientWidth - 2), H = Math.max(260, main.clientHeight - 4);
    shown = p;
    const css = getComputedStyle(document.documentElement), of = n => css.getPropertyValue(n).trim(), c = { ...THEMES[dark ? 'dark' : 'light'], bg: of('--bg'), ink: of('--ink'), soft: of('--soft'), grid: of('--line') }, { svg, slots, line } = draw(p, W, H, c);
    const tip = h('div', { class: 'pv-tip', hidden: true }), box = h('div', { class: 'pv-chart', tabIndex: 0, role: 'img', 'aria-label': `${caption()}. Use the arrow keys to read each value, or open the Table tab.` });
    box.append(svg, tip); main.replaceChildren(box);
    let at = -1;
    const exact = x => x == null ? 'no value' : p.unit ? x.toFixed(2) + '%' : x.toLocaleString('en-IN', { maximumFractionDigits: 4 });
    const show = i => {
      at = i;
      svg.querySelectorAll('[data-cat]').forEach(e => { e.style.opacity = i < 0 || +e.dataset.cat === i ? '' : '.45'; });
      svg.querySelectorAll('[data-dot]').forEach(e => e.setAttribute('visibility', e.dataset.keep || +e.dataset.dot === i ? 'visible' : 'hidden'));
      const cross = svg.querySelector('[data-cross]');
      tip.hidden = i < 0; if (cross) cross.setAttribute('visibility', i < 0 ? 'hidden' : 'visible');
      if (i < 0) return;
      const q = slots[i];
      if (cross) cross.setAttribute('transform', `translate(${q.at} 0)`);
      tip.replaceChildren(h('div', { class: 'soft' }, p.cats[i]), ...p.series.map((x, k) => h('div', { class: 'pv-tr' }, h('i', { style: `background:${x.other || p.pie && p.cats[i] === p.other ? c.other : c.series[p.pie ? i : k]}` }), h('b', {}, exact(x.vals[i])), p.pie ? h('span', { class: 'soft' }, `${(x.vals[i] / p.sum * 100).toFixed(1)}%`) : null, p.series.length > 1 ? h('span', { class: 'soft' }, x.name) : null)));
      const w = tip.offsetWidth, hh = tip.offsetHeight, y = p.kind === 'bar' ? q.y + q.h + 4 : q.y + 6;
      tip.style.left = Math.max(4, q.at + 14 + w > W ? q.at - w - 14 : q.at + 14) + 'px'; tip.style.top = Math.max(4, y + hh > svg.getAttribute('height') ? q.y - hh - 4 : y) + 'px';
    };
    const find = e => { const b = svg.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top; return slots.findIndex(q => q.hit ? q.hit(x, y) : x >= q.x && x < q.x + q.w && y >= q.y - (line ? 20 : 0) && y < q.y + q.h + (p.kind === 'bar' ? 0 : 24)); };
    box.onpointermove = e => { const i = find(e); if (i !== at) show(i); };
    box.onpointerleave = () => show(-1);
    box.onblur = () => show(-1);
    box.onkeydown = e => { const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (step) { e.preventDefault(); show(Math.max(0, Math.min(p.cats.length - 1, at + step))); } };
    say(p.notes.join(' '));
  }

  // --- saving
  const out = async f => { if (!data?.rows.length) return say('There is nothing to save yet.', true); try { await f(); } catch (e) { say(e.message, true); } };
  function file(blob, ext) {
    const a = h('a', { href: URL.createObjectURL(blob), download: `${caption().replace(/[^\p{L}\p{N} ._-]+/gu, '').trim().slice(0, 80) || title || 'pivot'}.${ext}` });
    d.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    say(`Saved ${a.download} to your downloads.`);
  }
  function csv() {
    const q = x => /[",\r\n]/.test(x) ? `"${x.replaceAll('"', '""')}"` : x;
    let rows = grid(true);
    if (s.view === 'chart') { const p = plan(); rows = [[s.rows.map(field).join(' / ') || 'Rows', ...p.series.map(x => x.name)], ...p.cats.map((c, i) => [c, ...p.series.map(x => x.vals[i] == null ? '' : String(x.vals[i]))])]; if (!p.pie && !p.series.some(x => x.other) && p.cats.length === data.rows.length && s.values.length === 1) rows = grid(true); }
    file(new Blob(['\ufeff' + rows.map(r => r.map(q).join(',')).join('\r\n') + '\r\n'], { type: 'text/csv' }), 'csv');
  }
  async function picture() { // always on white, so it fits a slide or a mail
    say('Making the picture…');
    const from = data.capped ? `From the first ${num(data.n)} rows only.` : '';
    if (s.view === 'chart') { const p = shown || plan(); return file(await png(draw({ ...p, title: caption(), note: p.notes.join(' ') }, 1100, 560, THEMES.light).svg), 'png'); }
    const g = grid(false, 60), k = s.rows.length, wide = g[0].length > 14, cut = r => wide ? [...r.slice(0, 13), '…'] : r;
    const less = [data.rows.length > 60 ? `First 60 of ${num(data.rows.length)} rows; the total covers all of them.` : '', wide ? `First 13 of ${g[0].length} columns.` : '', from].filter(Boolean).join(' ');
    file(await png(drawTable(g.map(cut), g[0].map((_, i) => i >= k), THEMES.light, { title: caption(), note: less, bold: k && data.rows.length > 1 ? 1 : 0 })), 'png');
  }
  choices(); load();
}
