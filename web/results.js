// Results panel: progress strip, rows, summary, stages and download.
import { $, h, api, toast, ask, menu, num, short, bytes, dur, copy, debounce, icon } from './lib.js';
import { app, tab, live, curRun, keyFor } from './state.js';
import { makeGrid, copyRun } from './grid.js';
import { openPivot } from './pivot.js';
import { resultToSheet } from './push.js';

let sig = null, grid = null;
const FORMATS = [['CSV', 'csv', 'CSV'], ['Excel (.xlsx)', 'xlsx', 'Excel'], ['CSV (.zip)', 'zip', 'zip'], ['Parquet', 'parquet', 'Parquet'], ['JSON lines', 'jsonl', 'JSON']]; // the last one used comes back on the button
const LABEL = { waiting: 'Waiting', running: 'Running', finished: 'Finished', failed: 'Failed', cancelled: 'Killed', skipped: 'Skipped', lost: 'No longer kept' };

export function render(force) {
  const t = tab(), r = curRun(t), box = $('#results');
  if (!t) return;
  const view = t.view || 'rows';
  const s = !r ? 'none ' + t.id : JSON.stringify([t.id, r.id, r.state, r.columns?.length || 0, r.capped, r.warnings?.length, view, t.runs.map(x => [x.id, x.state])]);
  if (!force && s === sig) {
    if (r) { strip(r); grid?.grow(); if (view === 'stages' && live(r)) stagesInto($('#stages'), r); }
    return;
  }
  sig = s;
  grid?.dispose(); grid = null;
  if (!r) {
    box.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'corner' }, layoutButton()), app.settings.profiles.length ? `Results appear here. Press Run or ${keyFor('run')}.` : 'Add your Trino connection to start.',
      app.settings.profiles.length ? null : h('div', {}, h('button', { class: 'primary', onclick: () => app.openSettings('connections') }, 'Set up connection'))));
    return;
  }
  const kids = [h('div', { id: 'strip' }), bar(t, r, view)];
  if (r.capped) kids.push(h('div', { class: 'note' }, `Stopped at ${num(r.nrows)} rows; the rest was cancelled on the cluster.`,
    h('button', { class: 'link', onclick: () => app.rerun(r, 0) }, 'Fetch all rows')));
  if (r.warnings?.length) kids.push(h('div', { class: 'note' }, r.warnings.join('  ')));
  kids.push(...pane(r, view));
  box.replaceChildren(...kids);
  strip(r);
  grid?.mounted();
}

function bar(t, r, view) {
  const has = r.columns?.length > 0, ended = !live(r);
  const tabBtn = (id, label) => h('button', { role: 'tab', 'aria-selected': String(view === id), onclick: () => { t.view = id; render(); } }, label);
  const out = h('div', { class: 'rbar' }, tabBtn('rows', 'Rows'), tabBtn('summary', 'Summary'), tabBtn('stages', 'Stages'));
  if (has && r.state !== 'lost') out.append(h('button', { class: 'plain', disabled: !ended || !r.nrows, title: `Copy the rows with their headings, up to ${num(app.settings.copyMax)}, ready to paste into Excel or Sheets`, onclick: e => copyAll(r, e.currentTarget) }, 'Copy'));
  if (t.runs.length > 1) t.runs.forEach((x, i) => out.append(h('button', { class: 'stmt', 'aria-selected': String(i === t.cur), title: x.sql.slice(0, 400), onclick: () => { t.cur = i; t.pinned = true; render(); } },
    `${i + 1}`, x.state === 'failed' ? h('span', { class: 'bad' }, ' failed') : x.state === 'finished' ? h('span', { class: 'ok' }, ' ✓') : x.state === 'skipped' ? ' skipped' : live(x) ? ' …' : '')));
  out.append(h('span', { class: 'grow' }));
  if (has && r.state !== 'lost') {
    if (view === 'rows') {
      const f = debounce(q => grid?.find(q), 250);
      out.append(h('input', { type: 'search', placeholder: 'Find in rows', 'aria-label': 'Find in rows', value: r.ui?.find || '', disabled: !ended, oninput: e => f(e.target.value.trim()) }));
    }
    out.append(h('button', { class: 'plain', disabled: !ended || !r.nrows, title: 'Summarise these rows as a pivot table or a chart', onclick: () => openPivot(r, t.title) }, 'Pivot and chart'));
    const last = FORMATS.find(f => f[1] === localStorage.format) || FORMATS[0], get = f => { localStorage.format = f; download(r, f, t.title); render(true); };
    out.append(h('span', { class: 'duo' }, h('button', { class: 'plain', disabled: !ended, title: `Download these rows as ${last[0]}`, onclick: () => get(last[1]) }, `Download ${last[2]}`),
      h('button', { class: 'plain', disabled: !ended, title: 'Other file types', 'aria-label': 'Other file types', 'aria-haspopup': 'menu', onclick: e => menu(e.currentTarget, [...FORMATS.map(([l, f]) => [(f === last[1] ? '✓ ' : '') + l, () => get(f)]),
        ...(app.remote || !r.nrows ? [] : [['Open in Google Sheets', () => toSheet(r, t.title)]])]) }, '▾')));
  }
  out.append(layoutButton());
  return out;
}

const layoutButton = () => { const on = app.beside(), t = on ? 'Show the results below the query' : 'Show the results to the right of the query'; return h('button', { class: 'plain lay', title: `${t} (${keyFor('layout')})`, 'aria-label': t, onclick: () => app.setBeside(!on) }, icon(on ? 'M2.5 3h11v10h-11zM2.5 8.5h11' : 'M2.5 3h11v10h-11zM8.5 3v10')); };

async function copyAll(r, btn) {
  if (btn) btn.disabled = true;
  try {
    const { n, total, full } = await copyRun(r, app.settings.copyMax), rows = `${num(n)} ${n === 1 ? 'row' : 'rows'}`;
    toast(n < total ? `Copied the first ${num(n)} of ${num(total)} rows${full ? ', as much as the browser handles well' : ''}. Use Download for the rest.` : `Copied ${rows} with headings`);
    return true;
  } catch (e) { toast(e.message || "Couldn't copy.", true); return false; } finally { if (btn) btn.disabled = false; }
}

const toSheet = (r, name) => resultToSheet(r, name, () => copyAll(r), whole);

/** The result to save: when it stopped at the row limit, asks whether to fetch the rest first. Null when cancelled. */
async function whole(r) {
  if (r.capped) {
    const what = await ask('Get all rows?', h('p', {}, `Only the first ${num(r.nrows)} rows were fetched. To get everything, the query runs again without a limit.`),
      [['Cancel', null], [`Only these ${num(r.nrows)}`, 'part'], ['Run again for all rows', 'all', 'primary']]);
    if (!what) return null;
    if (what === 'all') {
      const t = tab(), ids = await app.rerun(r, 0);
      if (!ids) return null;
      const full = t.runs.find(x => x.id === ids[0]);
      while (live(full)) await new Promise(ok => setTimeout(ok, 300));
      if (full.state !== 'finished') return null;
      r = full;
    }
  }
  return r;
}

async function download(r, format, name) {
  r = await whole(r);
  if (!r) return;
  try {
    const { url } = await api('run/export', { id: r.id, format, name });
    const a = h('a', { href: url, download: '' });
    document.body.append(a); a.click(); a.remove();
    toast(r.nrows > 50000 ? `Preparing ${num(r.nrows)} rows. The download starts when the file is ready.` : 'Download started');
  } catch (e) { toast(e.message, true); }
}

function pane(r, view) {
  if (view === 'stages') { const p = h('div', { class: 'pane', id: 'stages' }); stagesInto(p, r); return [p]; }
  const say = (...x) => [h('div', { class: 'pane empty' }, ...x)];
  if (r.state === 'lost') return say('This result is no longer kept.', h('div', {}, h('button', { class: 'plain', onclick: () => app.rerun(r) }, 'Run again')));
  if (r.state === 'skipped') return say('Not run, because an earlier statement did not finish.');
  if (r.error && r.state === 'failed') return [errorBox(r)];
  if (!r.columns?.length) {
    if (live(r)) return say(r.stats?.queued || r.stats?.state === 'QUEUED' ? 'Queued on the cluster…' : 'Waiting for the first rows…');
    if (r.state === 'cancelled') return say('Killed before any rows arrived.');
    return say(`Done. ${r.update || 'Statement'} finished` + (r.stats?.updateCount != null ? `, ${num(r.stats.updateCount)} rows changed.` : '.'));
  }
  if (view === 'summary') { const p = h('div', { class: 'pane' }); summaryInto(p, r); return [p]; }
  r.ui ??= {};
  grid = makeGrid(r, r.ui);
  return [grid.el, grid.foot];
}

function errorBox(r) {
  const e = r.error;
  return h('div', { class: 'pane' }, h('div', { class: 'err', role: 'alert' }, h('pre', {}, e.message),
    e.line ? h('button', { class: 'plain', onclick: () => app.goTo(r) }, 'Go to error') : null,
    e.login ? h('button', { class: 'plain', onclick: () => app.openSettings('connections') }, 'Open connection settings')
      : app.remote ? null : h('button', { class: 'plain', onclick: () => app.askClaude('Fix the error from the last run.') }, 'Fix with AI'),
    h('button', { class: 'plain', onclick: () => copy(e.message) }, 'Copy')));
}

/** Trino's own figure when it sends one, otherwise finished splits. Null when there is nothing to go on. */
export function percent(r) {
  if (r.state === 'finished') return r.capped ? null : 100;
  if (!['running', 'cancelled', 'failed'].includes(r.state)) return null;
  const s = r.stats || {}, v = s.progressPercentage ?? (s.totalSplits ? s.completedSplits / s.totalSplits * 100 : null);
  return v == null ? null : Math.max(0, Math.min(r.state === 'running' ? 99 : 100, Math.floor(v)));
}
function strip(r) {
  const s = r.stats || {}, tot = s.totalSplits || 0, pct = x => (tot ? Math.min(100, x / tot * 100) : 0) + '%', box = $('#strip');
  const whole = r.state === 'finished', done = whole ? '100%' : pct(s.completedSplits || 0); // stopped at the row limit is finished too
  const it = (label, val, title) => h('span', { title: title || '' }, label + ' ', h('b', {}, val));
  if (!box.firstChild) box.append(h('div', { class: 'splits' }, h('i', { class: 'd' }), h('i', { class: 'r' })), h('div', { class: 'stats' }), h('span', { class: 'pct' }));
  const [bar, stats, pc] = box.children, p = percent(r);
  pc.textContent = p == null ? '' : p + '%'; pc.className = 'pct ' + r.state; pc.title = 'Share of the work Trino has finished so far. It can pause or slow down as new stages start.';
  bar.className = 'splits ' + r.state;
  bar.children[0].style.width = done; bar.children[1].style.width = whole ? 0 : pct(s.runningSplits || 0);
  if (stats.contains(document.activeElement) || stats.matches(':active')) return; // don't rebuild under a click
  const q = live(r) && s.state === 'QUEUED';
  stats.replaceChildren(...[
    h('span', { class: 'state ' + r.state }, live(r) && r.killing ? 'Killing…' : q ? 'Queued' : LABEL[r.state] || r.state),
    r.state === 'cancelled' && r.killed === false ? h('span', { class: 'bad', title: 'Open the query in Trino to check that it has ended.' }, 'Trino did not confirm') : null,
    r.state === 'lost' ? null : it('Time', dur(r.elapsed)),
    r.columns?.length ? it('Rows', num(r.nrows)) : null,
    tot ? it('Splits', `${num(s.completedSplits || 0)} / ${num(tot)}`, `${num(s.runningSplits || 0)} running, ${num(s.queuedSplits || 0)} queued`) : null,
    s.processedRows != null ? it('Read', `${short(s.processedRows)} rows${s.processedBytes != null ? ', ' + bytes(s.processedBytes) : ''}`) : null,
    s.cpuTimeMillis != null ? it('CPU', dur(s.cpuTimeMillis)) : null,
    s.peakMemoryBytes != null ? it('Peak memory', bytes(s.peakMemoryBytes)) : null,
    s.queuedTimeMillis > 1000 ? it('Queued', dur(s.queuedTimeMillis)) : null,
    r.qid ? h('span', {}, 'Query ', h('button', { class: 'link code', title: 'Copy query ID', onclick: () => copy(r.qid) }, r.qid)) : null,
    /^https?:/.test(r.info || '') ? h('a', { href: r.info, target: '_blank', rel: 'noreferrer', style: 'color:var(--brand)' }, 'Open in Trino') : null,
  ].filter(Boolean));
}

function stagesInto(p, r) {
  if (!p) return;
  if (!r.stages?.length) { p.replaceChildren(h('div', { class: 'empty' }, 'No stage details for this query.')); return; }
  p.replaceChildren(h('table', { class: 'sum' }, h('thead', {}, h('tr', {}, ['Stage', 'State'].map(x => h('th', {}, x)), ['Splits', 'Rows', 'Data', 'CPU', 'Nodes'].map(x => h('th', { class: 'r' }, x)))),
    h('tbody', {}, r.stages.map(s => h('tr', {}, h('td', { style: `padding-left:${12 + s.depth * 14}px` }, s.id ?? ''), h('td', {}, s.state || ''),
      [`${num(s.completed)} / ${num(s.total)}`, short(s.rows), bytes(s.bytes), dur(s.cpu), num(s.nodes)].map(x => h('td', { class: 'r' }, x)))))));
}

async function summaryInto(p, r) {
  if (live(r)) { p.append(h('div', { class: 'empty' }, 'The summary is ready once the query finishes.')); return; }
  p.append(h('div', { class: 'empty' }, 'Working out the summary…'));
  try { r.summary ??= await api('run/profile', { id: r.id }); } catch (e) { p.replaceChildren(h('div', { class: 'empty bad' }, e.message)); return; }
  const n = r.summary.rows, f = x => x == null ? '–' : x.toLocaleString('en-IN', { maximumFractionDigits: 4 });
  p.replaceChildren(h('table', { class: 'sum' },
    h('thead', {}, h('tr', {}, h('th', {}, 'Column'), h('th', { class: 'r' }, 'Nulls'), h('th', { class: 'r' }, 'Distinct'), h('th', {}, 'Min'), h('th', {}, 'Max'), h('th', { class: 'r' }, 'Average'), h('th', { class: 'r' }, 'Sum'), h('th', {}, 'Top values'))),
    h('tbody', {}, r.summary.columns.map(c => h('tr', {},
      h('td', {}, h('b', {}, c.name), h('div', { class: 'soft code' }, c.type)),
      h('td', { class: 'r' }, num(c.nulls), c.nulls ? h('div', { class: 'soft' }, (c.nulls / n * 100).toFixed(1) + '%') : null),
      h('td', { class: 'r' }, num(c.distinct) + (c.distinctMore ? '+' : '')),
      h('td', { title: c.min || '' }, c.min ?? '–'), h('td', { title: c.max || '' }, c.max ?? '–'),
      h('td', { class: 'r' }, f(c.avg)), h('td', { class: 'r' }, f(c.sum)),
      h('td', {}, c.top.length ? h('div', { class: 'freq' }, c.top.map(([v, k]) => [h('span', { title: v }, v === '' ? '(empty)' : v), h('span', {}, `${num(k)} (${(k / n * 100).toFixed(1)}%)`)])) : h('span', { class: 'soft' }, c.distinct ? 'All different' : '–')))))),
  h('div', { class: 'empty' }, r.capped ? `Covers the ${num(n)} rows fetched, not the full result.` : `Covers all ${num(n)} rows.`));
}
