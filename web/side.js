// Left panel: table browser, history, saved queries and the query base.
import { $, h, api, toast, ask, menu, num, dur, debounce, copy } from './lib.js';
import { app, tab, profile } from './state.js';
import { meta } from './sql.js';

const VIEWS = [['tables', 'Tables'], ['history', 'History'], ['saved', 'Saved'], ['base', 'Queries']];
let view = localStorage.side || 'tables', turn = 0;
const open = new Set();

const icon = d => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('width', 15); s.setAttribute('height', 15); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', 'currentColor'); p.setAttribute('stroke-width', 1.5); p.setAttribute('stroke-linecap', 'round'); p.setAttribute('stroke-linejoin', 'round'); s.append(p); return s; };

// Pinned: always there. Not pinned: a narrow strip that opens the panel over the editor until you click elsewhere.
const cls = document.body.classList;
export const pinned = () => localStorage.sidePin !== '0';
const slide = on => { cls.toggle('peek', on); rail(); };
export function pin(on) { localStorage.sidePin = on ? '1' : '0'; cls.toggle('unpinned', !on); slide(false); show(); }
/** Shortcut: hides a pinned panel, or opens and closes it over the editor. */
export const toggle = () => pinned() ? pin(false) : slide(!cls.contains('peek'));
function rail() {
  const on = cls.contains('peek');
  $('#rail').replaceChildren(h('button', { title: 'Keep the panel open', 'aria-label': 'Keep the panel open', onclick: () => pin(true) }, icon('M3.5 3.5 8 8l-4.5 4.5M8 3.5 12.5 8 8 12.5')),
    ...VIEWS.map(([id, label]) => h('button', { title: label, 'aria-label': label, 'aria-pressed': String(on && id === view), onclick: () => { if (on && id === view) return slide(false); slide(true); show(id); } }, label[0])));
}
export function init() {
  cls.toggle('unpinned', !pinned());
  addEventListener('pointerdown', e => { if (cls.contains('peek') && !e.target.closest('#side,#rail,dialog,.menu,#toasts')) slide(false); }, true);
  addEventListener('keydown', e => { if (e.key === 'Escape' && cls.contains('peek') && !document.querySelector('dialog[open],.menu')) { slide(false); app.editor?.focus(); } });
  $('#side-find').addEventListener('input', debounce(show, 180));
  show();
}
export function show(v) {
  if (typeof v === 'string') { view = localStorage.side = v; $('#side-find').value = ''; }
  $('#side-tabs').replaceChildren(...VIEWS.map(([id, label]) => h('button', { role: 'tab', 'aria-selected': String(id === view), onclick: () => show(id), title: label, 'aria-label': label }, h('span', { class: 'word' }, label), h('span', { class: 'ini' }, label[0]))),
    h('button', { id: 'side-pin', title: pinned() ? 'Hide this panel (Alt+B)' : 'Keep this panel open', 'aria-label': pinned() ? 'Hide this panel' : 'Keep this panel open', onclick: () => pin(!pinned()) }, icon(pinned() ? 'M8 3.5 3.5 8 8 12.5M12.5 3.5 8 8l4.5 4.5' : 'M8 9.5V14M5 9.5h6L9.8 6.2V2.5H6.2v3.7z')));
  rail();
  $('#side-find').placeholder = { tables: 'Find a table', history: 'Search past runs', saved: 'Filter saved queries', base: 'Search your queries' }[view];
  return ({ tables, history, saved, base })[view]($('#side-find').value.trim(), ++turn).catch(e => empty(e.message, ['Try again', () => show()]));
}
export const refresh = v => { if (v === view) show(); };
const fill = (...k) => $('#side-body').replaceChildren(...k.flat());
const empty = (text, btn) => fill(h('div', { class: 'empty' }, text, btn ? h('div', {}, h('button', { class: 'plain', onclick: btn[1] }, btn[0])) : null));

// --- tables
const q = n => /^[a-z_]\w*$/i.test(n) ? n : `"${n}"`;
const press = f => ({ onclick: f, tabIndex: 0, onkeydown: e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); f(e); } } });
const act = (label, title, f) => h('button', { class: 'act', title, onclick: e => { e.stopPropagation(); f(e); } }, label);

async function tables(find, me) {
  if (!profile()) return empty('Connect to Trino to browse tables.', ['Set up connection', () => app.openSettings('connections')]);
  if (find) {
    const w = find.toLowerCase().split(/\s+/);
    const hit = meta.tables.filter(t => w.every(x => t.name.toLowerCase().includes(x))).slice(0, 300);
    if (!hit.length) return empty('No match among the tables loaded so far. Open a schema below to load its tables, then search again.', ['Browse schemas', () => { $('#side-find').value = ''; show(); }]);
    return fill(hit.map(t => tableNode(t.name, 0, t.name, t.uses)));
  }
  const out = [], used = meta.tables.filter(t => t.uses).slice(0, 12);
  if (used.length) out.push(head('Often used'), ...used.map(t => tableNode(t.name, 0, t.name, t.uses)), head('All catalogs'));
  const slot = h('div', {}, h('div', { class: 'empty' }, 'Loading catalogs…'));
  fill(...out, slot);
  try {
    const cats = await meta.get('catalogs', '', { interactive: true });
    if (me === turn) slot.replaceChildren(...cats.map(c => branch(c, 0, c, 'schemas', s => branch(s, 1, `${c}.${s}`, 'tables', t => tableNode(`${c}.${s}.${t}`, 2, t)))));
  } catch (e) {
    slot.replaceChildren(h('div', { class: 'empty' }, e.message, h('div', {}, h('button', { class: 'plain', onclick: () => show() }, 'Try again'))));
  }
}
const head = t => h('div', { class: 'soft', style: 'padding:8px 10px 3px;font-size:12px;font-weight:650' }, t);

/** A node whose children load the first time it opens. */
function branch(label, depth, path, kind, child, extra = {}) {
  const kids = h('div', { hidden: true }), tw = h('span', { class: 'tw' }, '▸');
  let loaded = false;
  const load = async fresh => {
    loaded = true;
    kids.replaceChildren(h('div', { class: 'soft', style: `padding:2px 8px 2px ${26 + depth * 14}px` }, 'Loading…'));
    try {
      const items = await meta.get(kind, path, { interactive: true, ...(fresh ? { refresh: true } : {}) });
      kids.replaceChildren(...(items.length ? items.map(child) : [h('div', { class: 'soft', style: `padding:2px 8px 2px ${26 + depth * 14}px` }, 'Nothing here')]));
      if (kind === 'tables') meta.loadTables().catch(() => {});
    } catch (e) {
      loaded = false;
      kids.replaceChildren(h('div', { class: 'bad', style: `padding:2px 8px 4px ${26 + depth * 14}px` }, e.message));
    }
  };
  const set = on => { kids.hidden = !on; tw.textContent = on ? '▾' : '▸'; on ? open.add(path) : open.delete(path); if (on && !loaded) load(); };
  const node = h('div', { class: kind === 'columns' ? 'node table' : 'node', title: extra.title || path, style: `padding-left:${8 + depth * 14}px`, ...press(() => set(kids.hidden)) },
    tw, h('span', { class: 't' }, label), extra.note ? h('span', { class: 'ty' }, extra.note) : null, h('span', { class: 'acts' }, extra.acts || null, act('↻', 'Reload from Trino', () => { set(true); load(true); })));
  if (open.has(path)) set(true);
  return h('div', {}, node, kids);
}
/** The table's own name first, where it lives below it. */
const placed = n => { const p = n.split('.'); return [p.pop(), h('small', {}, p.join('.'))]; };
function tableNode(name, depth, label, uses) {
  const full = name.split('.').length === 2 && meta.catalog ? `${meta.catalog}.${name}` : name;
  return branch(/\./.test(label) ? placed(label) : label, depth, full, 'columns', c => h('div', { class: 'node', style: `padding-left:${26 + depth * 14}px`, title: `${c.name} ${c.type}${c.comment ? '\n' + c.comment : ''}\nClick to insert`, ...press(() => app.insert(q(c.name))) },
    h('span', { class: 't' }, c.name), h('span', { class: 'ty' }, c.type + (c.part ? ' · partition' : ''))),
  { title: name + (uses ? `\nUsed ${uses} times in your queries` : ''), acts: [act('Insert', 'Insert the name at the cursor', () => app.insert(name.split('.').map(q).join('.'))), act('Preview', 'Open a preview query', () => preview(full))] });
}
async function preview(name) {
  let where = '';
  try {
    const parts = app.partCols(), p = (await meta.get('columns', name, { interactive: true })).find(c => c.part || parts.includes(c.name.toLowerCase()));
    if (p) {
      const day = "current_date - interval '1' day";
      const v = /^date/.test(p.type) ? day : /^timestamp/.test(p.type) ? day : /int/.test(p.type) ? `cast(date_format(${day}, '%Y%m%d') as ${p.type})` : `cast(${day} as varchar)`;
      where = `\n  WHERE ${q(p.name)} >= ${v}`;
    }
  } catch (e) { toast(e.message, true); }
  app.openTab({ title: name.split('.').pop(), sql: `SELECT *\n  FROM ${name.split('.').map(q).join('.')}${where}\n  LIMIT 100` });
}

// --- lists
const when = ts => { const d = new Date(ts * 1000), day = d.toDateString() === new Date().toDateString(); return d.toLocaleString('en-IN', day ? { hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
const peek = sql => sql.replace(/\s+/g, ' ').slice(0, 220);

async function history(find, me) {
  const { items } = await api('history', { q: find });
  if (me !== turn) return;
  if (!items.length) return empty(find ? 'No past run matches.' : 'Every query you run is listed here.');
  const cls = { finished: 'ok', failed: 'bad' };
  fill(items.map(r => h('div', { class: 'item', title: r.error || 'Open in a new tab', ...press(() => app.openTab({ title: 'From history', sql: r.sql })) },
    h('pre', {}, peek(r.sql)),
    h('div', { class: 'meta' }, h('span', {}, when(r.ts)), h('span', { class: cls[r.state] || '' }, { finished: 'Finished', failed: 'Failed', cancelled: 'Stopped' }[r.state] || r.state), h('span', {}, dur(r.elapsed)), r.state === 'finished' ? h('span', {}, num(r.nrows) + ' rows') : null))));
}
async function saved(find, me) {
  const { items } = await api('saved');
  if (me !== turn) return;
  const w = find.toLowerCase(), hit = items.filter(s => [s.title, s.project, s.requester, s.notes, s.sql].join(' ').toLowerCase().includes(w));
  if (!hit.length) return empty(items.length ? 'No saved query matches.' : 'Save a query to keep it here. Saved queries also feed your suggestions.');
  const grouped = items.some(s => s.project);
  let last = null;
  fill(hit.flatMap(s => {
    const p = s.project || 'No project', top = grouped && p !== last ? [head(p)] : [], sent = s.pushed ? JSON.parse(s.pushed) : null, stored = s.tabled ? JSON.parse(s.tabled) : null;
    last = p;
    return [...top, h('div', { class: 'item', title: [s.requester && `Requested by ${s.requester}`, s.notes].filter(Boolean).join('\n') || 'Open in a tab', ...press(() => app.openTab({ title: s.title, sql: s.sql, savedId: s.id })) },
      h('b', {}, s.title), h('pre', {}, peek(s.sql)),
      h('div', { class: 'meta' }, h('span', {}, when(s.ts)), sent ? h('a', { href: sent.link, target: '_blank', rel: 'noreferrer', style: 'color:var(--ok)', title: `Added on ${when(sent.ts)}`, onclick: e => e.stopPropagation() }, `In ${sent.tab}`) : null,
        stored ? h('span', { class: 'ok', title: `Added to ${stored.table} on ${when(stored.ts)}` }, 'In table') : null, h('span', { class: 'grow' }),
        app.places().map(p => h('button', { class: 'link', title: `Add as a new row in your ${p.name}`, onclick: e => { e.stopPropagation(); p.add(s.id); } }, p.label)),
        h('button', { class: 'link', 'aria-label': `More for ${s.title}`, onclick: e => { e.stopPropagation(); menu(e.currentTarget, [['Add to Google Sheet', () => app.pushSaved(s.id)], ['Add to Trino table', () => app.pushTable([s.id])], ['Edit details…', () => details(s)], ['Delete', () => remove(s)]]); } }, 'More')))];
  }));
}
async function details(s) {
  const i = Object.fromEntries(['title', 'project', 'requester', 'notes'].map(k => [k, h('input', { value: s[k] || '', 'aria-label': k })]));
  const v = await ask('Edit details', h('div', {}, h('div', { class: 'f', style: 'grid-template-columns:110px minmax(0,1fr)' }, h('label', {}, 'Name'), i.title, h('label', {}, 'Project'), i.project, h('label', {}, 'Requested by'), i.requester, h('label', {}, 'Notes'), i.notes), h('p', { class: 'soft' }, 'Rows already in your Google Sheet or Trino table stay as they are.')), [['Cancel', null], ['Save', () => Object.fromEntries(Object.entries(i).map(([k, x]) => [k, x.value.trim()])), 'primary']]);
  if (!v) return;
  try { await api('saved/put', { id: s.id, sql: s.sql, ...v, title: v.title || s.title }); show(); } catch (e) { toast(e.message, true); }
}
async function remove(s) {
  if (!await ask('Delete this saved query?', h('p', {}, `"${s.title}" will be removed from the app. Open tabs keep their copy, and rows in your Google Sheet and Trino table stay.`), [['Cancel', null], ['Delete', 'yes', 'primary']])) return;
  try { await api('saved/delete', { id: s.id }); } catch (e) { return toast(e.message, true); }
  app.tabs.forEach(t => { if (t.savedId === s.id) t.savedId = null; });
  show();
}
async function base(find, me) {
  const { items, total } = await api('base/search', { q: find });
  if (me !== turn) return;
  if (!items.length) return empty(total ? 'No query matches.' : 'Add a Google Sheet or a file of past queries to search them and get suggestions from them.', total ? null : ['Add queries', () => app.openSettings('queries')]);
  const src = Object.fromEntries(app.settings.sources.map(s => [s.id, s.name]));
  fill(head(find ? items.length === 1 ? '1 match' : `${items.length}${items.length === 80 ? '+' : ''} matches` : `${num(total)} queries`), items.map(d => h('div', { class: 'item', title: 'Open in a new tab', ...press(() => app.openTab({ title: d.title.slice(0, 40) || 'From queries', sql: d.sql })), oncontextmenu: e => { e.preventDefault(); menu(e.currentTarget, [['Copy SQL', () => copy(d.sql)], ['Insert at cursor', () => app.insert(d.sql)]]); } },
    d.title ? h('b', {}, d.title) : null, h('pre', {}, peek(d.sql)), h('div', { class: 'meta' }, src[d.source] || { history: 'History', saved: 'Saved' }[d.source] || d.source))));
}
