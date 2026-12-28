// Start-up, tabs, the editor and running queries.
import { $, h, api, toast, ask, menu, debounce, APP } from './lib.js';
import { app, tab, profile, live, busy, curRun, ACTIONS, keyFor, combo, CAPS, THEMES } from './state.js';
import { lint, LIMIT } from './lint.js';
import { setup, meta, statements, statementAt, destructive, unfiltered, warm } from './sql.js';
import * as results from './results.js';
import * as side from './side.js';
import * as claude from './claude.js';
import { openSettings, redraw } from './settings.js';
import { pushSaved, ready as sheetReady } from './push.js';
import { pushTable, tableReady, short as tableName } from './table.js';

const { monaco } = window;
const uid = () => 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

// --- tabs
function makeTab(d = {}) {
  const t = { id: d.id || uid(), title: d.title || nextName(), catalog: d.catalog || '', schema: d.schema || '', savedId: d.savedId || null, runs: [], cur: 0, view: 'rows', viewState: null };
  t.model = monaco.editor.createModel(d.sql || '', 'trino');
  t.model.setEOL(monaco.editor.EndOfLineSequence.LF); // keeps offsets the same here and on the server
  t.model.onDidChangeContent(() => { monaco.editor.setModelMarkers(t.model, 'run', []); saveTabs(); if (t.id === app.active) { markStatement(); lookAhead(); checkSoon(); } });
  return t;
}
function nextName() {
  const used = new Set(app.tabs.map(t => t.title));
  let n = 1; while (used.has('Query ' + n)) n++;
  return 'Query ' + n;
}
app.sqlOf = t => t.model.getValue();
const snapshot = app.snapshot = () => ({ active: app.active, tabs: app.tabs.map(t => ({ id: t.id, title: t.title, sql: t.model.getValue(), catalog: t.catalog, schema: t.schema, savedId: t.savedId, runs: t.runs.filter(r => r.state !== 'lost').map(r => r.id), cur: t.cur, view: t.view })) });
let saving = false, dirty = false, saveFailed = false;
async function flush() {
  if (saving) { dirty = true; return; }
  saving = true;
  try { do { dirty = false; await api('tabs', snapshot()); } while (dirty); saveFailed = false; } catch (e) { if (!saveFailed) toast(e.offline ? `${APP} has stopped. Start ${app.launcher} again and keep this page open; new edits are saved once it is back.` : e.message, true); saveFailed = true; }
  saving = false;
}
const saveSoon = debounce(flush, 400);
let unsaved = false;
const saveTabs = () => { unsaved = true; saveSoon(); };

app.openTab = (d = {}) => {
  if (d.savedId) { const has = app.tabs.find(t => t.savedId === d.savedId); if (has) { app.activate(has.id); return has; } }
  const from = tab();
  const t = makeTab({ catalog: from?.catalog, schema: from?.schema, ...d });
  // An untouched empty tab is reused rather than left behind.
  if (from && !from.model.getValue().trim() && !from.runs.length && !from.savedId && d.sql) { app.tabs.splice(app.tabs.indexOf(from), 1, t); from.model.dispose(); }
  else app.tabs.splice(from ? app.tabs.indexOf(from) + 1 : 0, 0, t);
  app.activate(t.id);
  return t;
};
app.activate = id => {
  const from = tab();
  if (from && from.id !== id) from.viewState = app.editor.saveViewState();
  app.active = id;
  const t = tab();
  if (app.editor.getModel() !== t.model) { app.editor.setModel(t.model); if (t.viewState) app.editor.restoreViewState(t.viewState); }
  syncTop(); drawTabs(); results.render(); markStatement(); lookAhead(); saveTabs();
  $('#tabs .on')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (!document.querySelector('dialog[open]')) app.editor.focus();
};
const closed = []; // the latest closed tabs with a query, kept until the page is reloaded
function reopen(x = closed.at(-1)) {
  if (!x) return toast('There is no closed tab to bring back.');
  if (!closed.includes(x)) return;
  closed.splice(closed.indexOf(x), 1);
  const back = makeTab(x.d), only = app.tabs.length === 1 && app.tabs[0]; back.runs = x.t.runs; back.cur = x.t.cur; back.view = x.t.view;
  app.tabs.splice(Math.min(x.i, app.tabs.length), 0, back); app.activate(back.id);
  // The empty tab that took the place of the last one goes away again.
  if (only && !only.model.getValue().trim() && !only.runs.length && !only.savedId) { app.tabs.splice(app.tabs.indexOf(only), 1); only.model.dispose(); drawTabs(); saveTabs(); }
  poll(); // a run that was still going when the tab closed has ended since
}
function closeTab(t) {
  const i = app.tabs.indexOf(t), d = { ...snapshot().tabs[i] }, was = busy(t);
  if (was) cancel(t);
  app.tabs.splice(i, 1);
  if (!app.tabs.length) { app.active = null; app.openTab(); } else if (t.id === app.active) { app.active = null; app.activate(app.tabs[Math.min(i, app.tabs.length - 1)].id); } else drawTabs();
  t.model.dispose(); saveTabs();
  if (!d.sql.trim()) return;
  const x = { d, i, t };
  closed.push(x); if (closed.length > 20) closed.shift();
  toast(`Closed ${t.title}${was ? ' and killed its query' : ''}`, false, ['Undo', () => reopen(x)]);
}
/** A tab's element is made once and then only updated: replacing it under the mouse would lose the click. */
function tabEl(t) {
  if (t.el) return t.el;
  const x = h('button', { class: 'x', tabIndex: -1, onclick: e => { e.stopPropagation(); closeTab(t); } }, '×');
  return t.el = h('div', { class: 'tab', role: 'tab', 'data-id': t.id,
    onmousedown: e => { if (e.button === 1) e.preventDefault(); }, onauxclick: e => { if (e.button === 1) closeTab(t); },
    onclick: () => { t.unseen = false; if (t.id !== app.active) app.activate(t.id); },
    ondblclick: () => rename(t), oncontextmenu: e => { e.preventDefault(); menu(e.currentTarget, [['Rename', () => rename(t)], ['Duplicate', () => { app.activate(t.id); app.openTab({ title: t.title + ' copy', sql: t.model.getValue() || ' ' }); }], ['Add to Google Sheet', () => { app.activate(t.id); save('sheet'); }], ['Add to Trino table', () => { app.activate(t.id); save('table'); }], ...(busy(t) ? [['Kill query', () => cancel(t)]] : []), ['Close', () => closeTab(t)], ['Close other tabs', () => app.tabs.filter(x => x !== t).forEach(closeTab)]]); } },
  h('span', { class: 'name' }), h('span', { class: 'tp' }), x, h('span', { class: 'bar' }));
}
let addTab = null;
function drawTabs() {
  if ($('#tabs input')) return; // being renamed
  addTab ||= h('button', { class: 'add', 'aria-label': 'New tab', onclick: () => app.openTab() }, '+');
  addTab.title = `New tab (${keyFor('newTab')})`;
  for (const t of app.tabs) {
    const el = tabEl(t), [name, pc, x, bar] = el.children, on = t.id === app.active;
    const r = t.runs.find(live) || curRun(t), s = r?.stats || {}, p = live(r) ? results.percent(r) : null;
    el.classList.toggle('on', on); el.tabIndex = on ? 0 : -1; el.setAttribute('aria-selected', String(on)); el.title = t.title + '\nDouble-click to rename';
    if (name.textContent !== t.title) name.textContent = t.title;
    x.setAttribute('aria-label', `Close ${t.title}`);
    pc.hidden = p == null; pc.textContent = p == null ? '' : p + '%';
    const ended = !live(r) && r && ['finished', 'failed'].includes(r.state) && t.unseen;
    bar.hidden = !live(r) && !ended; bar.className = 'bar' + (ended ? ' ' + r.state : '');
    bar.style.width = live(r) ? (s.totalSplits ? Math.max(4, s.completedSplits / s.totalSplits * 100) : 4) + '%' : '';
  }
  const want = [...app.tabs.map(tabEl), addTab], box = $('#tabs');
  if (want.length !== box.children.length || want.some((el, i) => box.children[i] !== el)) box.replaceChildren(...want);
}
function rename(t) {
  const el = $(`#tabs [data-id="${t.id}"] .name`);
  if (!el) return;
  let over = false;
  const end = keep => { if (over) return; over = true; if (keep && box.value.trim()) t.title = box.value.trim().slice(0, 80); box.replaceWith(el); drawTabs(); saveTabs(); };
  const box = h('input', { value: t.title, 'aria-label': 'Tab name', onblur: () => end(true), onclick: e => e.stopPropagation(), ondblclick: e => e.stopPropagation(), onkeydown: e => { e.stopPropagation(); if (e.key === 'Enter') end(true); if (e.key === 'Escape') end(false); } });
  el.replaceWith(box); box.focus(); box.select();
}
const step = n => { const i = app.tabs.indexOf(tab()); app.activate(app.tabs[(i + n + app.tabs.length) % app.tabs.length].id); };

// --- editor
app.editorOptions = () => ({
  fontSize: app.settings.fontSize || 13, fontFamily: '"JetBrains Mono Variable", Consolas, monospace', fontLigatures: false, minimap: { enabled: false }, scrollBeyondLastLine: false, lineNumbersMinChars: 3,
  wordBasedSuggestions: 'off', smoothScrolling: true, tabSize: 2, detectIndentation: false, renderLineHighlight: 'line', stickyScroll: { enabled: false }, bracketPairColorization: { enabled: false }, unicodeHighlight: { ambiguousCharacters: false }, padding: { top: 8 },
});
const themeId = () => { const t = app.settings.theme; return t !== 'system' && THEMES[t] ? t : t === 'system' && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'; };
app.applySettings = () => {
  document.documentElement.dataset.theme = themeId(); document.documentElement.dataset.mode = THEMES[themeId()][1];
  monaco.editor.setTheme('studio-' + themeId()); checkSoon();
  app.editor?.updateOptions(app.editorOptions());
  fillCaps();
  for (const [id, k, t] of [['run', 'run', 'Run the current statement, or the selected text'], ['stop', 'stop', 'Kill the query on the cluster'], ['format', 'format', 'Format'], ['save', 'save', 'Save'], ['claude', 'claude', 'AI panel'], ['settings', 'settings', 'Settings']]) $('#btn-' + id).title = `${t} (${keyFor(k)})`;
  drawConn();
};
let marks;
function markStatement() {
  const m = app.editor.getModel(), text = m.getValue(), all = statements(text);
  if (all.length < 2) return marks.clear();
  const s = statementAt(text, m.getOffsetAt(app.editor.getPosition()));
  marks.set([{ range: monaco.Range.fromPositions(m.getPositionAt(s.start), m.getPositionAt(s.start + s.sql.length)), options: { isWholeLine: true, linesDecorationsClassName: 'cur-st' } }]);
}
const lookAhead = debounce(() => { if (profile() && app.conn === 'ok' && tab()) warm(tab().model.getValue()); }, 700); // columns are ready by the time you type an alias
app.currentStatement = () => { const m = app.editor.getModel(); return statementAt(m.getValue(), m.getOffsetAt(app.editor.getPosition())); };
app.insert = text => { app.editor.focus(); app.editor.executeEdits('insert', [{ range: app.editor.getSelection(), text, forceMoveMarkers: true }]); app.editor.pushUndoStop(); };
app.replaceSql = (t, sql) => { t.model.pushStackElement(); t.model.pushEditOperations([], [{ range: t.model.getFullModelRange(), text: sql }], () => null); t.model.pushStackElement(); };
app.goTo = r => {
  const pos = errorPos(tab(), r);
  if (!pos) return toast('The query has changed since this run.');
  app.editor.setPosition(pos); app.editor.revealPositionInCenterIfOutsideViewport(pos); app.editor.focus();
};
/** Where the server's line and column land in the tab, if that statement is still there. */
function errorPos(t, r) {
  const text = t.model.getValue();
  let at = r.offset || 0;
  if (text.substr(at, r.sql.length) !== r.sql) at = text.indexOf(r.sql);
  if (at < 0 || !r.error?.line) return null;
  const lines = r.sql.split('\n').slice(0, r.error.line - 1);
  return t.model.getPositionAt(at + lines.reduce((n, l) => n + l.length + 1, 0) + Math.max(0, (r.error.col || 1) - 1));
}
async function format() {
  const m = app.editor.getModel(), sel = app.editor.getSelection(), part = !sel.isEmpty(), range = part ? sel : m.getFullModelRange(), sql = m.getValueInRange(range);
  if (!sql.trim()) return;
  const v = m.getVersionId();
  try {
    const r = await api('format', { sql });
    if (!r.ok) return toast("Left as it is: formatting would have changed more than spacing and case.", true);
    if (m.isDisposed() || v !== m.getVersionId()) return;
    app.editor.pushUndoStop(); app.editor.executeEdits('format', [{ range, text: r.sql }]); app.editor.pushUndoStop();
  } catch (e) { toast(e.message, true); }
}
// Definite mistakes get a red underline a moment after you stop typing. Nothing is sent anywhere.
let heldBack = false; // something is wrong right at the cursor, so probably just not finished
const checkSoon = debounce(() => {
  const m = app.editor?.getModel();
  if (!m) return;
  const at = m.getOffsetAt(app.editor.getPosition()), found = app.settings.lint && m.getValueLength() <= LIMIT ? lint(m.getValue()) : [], show = found.filter(x => at < x.s || at > x.e + 1);
  heldBack = show.length < found.length;
  monaco.editor.setModelMarkers(m, 'lint', show.map(x => { const a = m.getPositionAt(x.s), b = m.getPositionAt(x.e); return { severity: monaco.MarkerSeverity.Error, message: x.text, startLineNumber: a.lineNumber, startColumn: a.column, endLineNumber: b.lineNumber, endColumn: b.column }; }));
}, 500);

/** Where saved queries can go with one click: what is set up, or the sheet when nothing is. */
app.places = () => { const all = [[sheetReady(), { name: 'Google Sheet', label: 'Add to sheet', add: id => pushSaved(id) }], [tableReady(), { name: 'Trino table', label: 'Add to table', add: id => pushTable([id]) }]], on = all.filter(x => x[0]); return (on.length ? on : all.slice(0, 1)).map(x => x[1]); };
/** Save dialog for a new query. to: 'sheet' or 'table' also adds it there. */
async function save(to) {
  const t = tab(), sql = t.model.getValue();
  if (!sql.trim()) return toast('There is nothing to save yet.');
  let d = { title: t.title };
  if (!t.savedId) {
    const r = await api('saved').catch(() => ({ items: [], lists: {} })), uniq = (...x) => [...new Set(x.flat().filter(Boolean))];
    const enter = e => { if (e.key === 'Enter') { e.preventDefault(); e.target.closest('dialog').querySelector('.primary').click(); } };
    const line = (label, value, list) => { const i = h('input', { value, 'aria-label': label, placeholder: label === 'Name' ? '' : 'Optional', list: list ? 'dl-' + label.split(' ')[0] : null, onkeydown: enter }); return [i, h('label', {}, label), h('div', {}, i, list ? h('datalist', { id: 'dl-' + label.split(' ')[0] }, list.map(value => h('option', { value }))) : null)]; };
    const [name, ...a] = line('Name', /^Query \d+$/.test(t.title) ? '' : t.title), [project, ...b] = line('Project', localStorage.project || '', uniq(r.items.map(x => x.project), r.lists.projects || []));
    const [who, ...c] = line('Requested by', '', uniq(r.lists.people || [], r.items.map(x => x.requester))), [notes, ...e] = line('Notes', '');
    const tick = (id, ready) => h('input', { type: 'checkbox', checked: to === id || (ready && localStorage['to-' + id] === '1') }), sheet = tick('sheet', sheetReady()), table = tick('table', tableReady());
    const row = (box, ready, on, off) => app.remote && !ready ? null : [h('span'), h('label', { class: 'check' }, box, h('span', {}, ready ? on() : off))];
    d = await ask('Save query', h('div', { class: 'f', style: 'grid-template-columns:110px minmax(0,1fr)' }, a, b, c, e,
      row(sheet, sheetReady(), () => `Also add to Google Sheet (${app.settings.sheetSetup.tab})`, 'Also add to a Google Sheet'), row(table, tableReady(), () => `Also add to Trino table (${tableName()})`, 'Also add to a Trino table')),
      [['Cancel', null], ['Save', () => ({ title: name.value.trim() || t.title, project: project.value.trim(), requester: who.value.trim(), notes: notes.value.trim(), sheet: sheet.checked, table: table.checked }), 'primary']]);
    if (!d) return;
    localStorage.project = d.project;
    for (const id of ['sheet', 'table']) if (to !== id) localStorage['to-' + id] = d[id] ? '1' : '';
  }
  try {
    const { sheet, table, ...rest } = d;
    t.savedId = (await api('saved/put', { id: t.savedId, sql, ...rest })).id;
    t.title = d.title; drawTabs(); saveTabs(); side.refresh('saved');
    const id = t.savedId;
    if (sheet || to === 'sheet') await pushSaved(id);
    if (table || to === 'table') await pushTable([id]);
    if (sheet || table || to === 'sheet' || to === 'table') return;
    const place = app.places()[0];
    toast(`Saved ${d.title}`, false, [place.label, () => place.add(id)]);
  } catch (e) { toast(e.message, true); }
}
/** The Fetch box starts at the number from Settings and can differ until the page is reloaded. */
function fillCaps() {
  const box = $('#cap');
  if (box.options.length) return;
  const n = app.settings.rowCap ?? 1000;
  box.replaceChildren(...[...CAPS, ...(CAPS.some(c => c[0] === n) ? [] : [[n, n.toLocaleString('en-IN') + ' rows']])].map(([value, label]) => h('option', { value: String(value), selected: value === n }, label)));
}
app.capChanged = () => { $('#cap').replaceChildren(); fillCaps(); };
app.pushSaved = pushSaved; app.pushTable = pushTable;

// --- running
app.partCols = () => (app.settings.partitionColumns || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
/** Returns true when every statement may run. */
async function cleared(stmts) {
  if (app.settings.confirmDestructive) {
    const bad = stmts.map(s => [destructive(s.sql), s.sql]).filter(x => x[0]);
    if (bad.length && !await ask(bad.length > 1 ? `Run ${bad.length} statements that change data?` : `Run this ${bad[0][0]}?`,
      h('div', {}, h('p', {}, `This changes data or tables on ${profile().name} and can't be undone from here.`), bad.map(b => h('pre', { class: 'snip', style: 'max-height:180px' }, b[1].slice(0, 1500)))),
      [['Cancel', null, 'plain'], ['Run it', 'yes', 'stop']])) return false;
  }
  if (app.settings.partitionGuard) {
    await Promise.all(stmts.slice(0, 10).map(s => warm(s.sql, 1500)));
    const miss = [...new Map(stmts.flatMap(s => unfiltered(s.sql, app.partCols()))).entries()];
    if (miss.length && !await ask('Run without a partition filter?', h('div', {}, h('p', {}, 'This may read the whole table:'), h('ul', {}, miss.map(([t, c]) => h('li', {}, h('code', {}, t), ' has no filter on ', h('code', {}, c))))),
      [['Go back', null, 'primary'], ['Run anyway', 'yes']])) return false;
  }
  return true;
}
let starting = false;
/** Start statements in a tab. Resolves with the run ids, or null if they were not started. */
app.start = async (t, stmts, cap) => {
  if (!profile()) { openSettings('connections'); return null; }
  if (starting || busy(t)) { toast('This tab is still running a query. Stop it, or use another tab.'); return null; }
  if (!stmts.length) { toast('There is nothing to run here.'); return null; }
  starting = true; syncRun();
  try {
    if (!await cleared(stmts)) return null;
    monaco.editor.setModelMarkers(t.model, 'run', []);
    const { runs } = await api('run', { tab: t.id, statements: stmts, cap: cap ?? Number($('#cap').value), catalog: t.catalog, schema: t.schema });
    t.runs = runs.map((id, i) => ({ id, ...stmts[i], state: 'waiting', stats: {}, columns: [], nrows: 0, elapsed: 0 }));
    t.cur = 0; t.pinned = false; t.unseen = false; if (t.view === 'stages') t.view = 'rows';
    app.refresh(); saveTabs(); poll();
    return runs;
  } catch (e) { toast(e.message, true); return null; } finally { starting = false; syncRun(); }
};
function run(all) {
  const t = tab(), m = t.model, sel = app.editor.getSelection(), text = m.getValue();
  let base = 0, list;
  if (all) list = statements(text);
  else if (!sel.isEmpty()) { base = m.getOffsetAt(sel.getStartPosition()); list = statements(m.getValueInRange(sel)); }
  else { const s = statementAt(text, m.getOffsetAt(app.editor.getPosition())); list = s ? [s] : []; }
  return app.start(t, list.map(s => ({ sql: s.sql, offset: base + s.start })));
}
app.rerun = (r, cap) => app.start(tab(), [{ sql: r.sql, offset: r.offset || 0 }], cap);
const cancel = t => api('run/cancel', { ids: t.runs.filter(live).map(r => { r.killing = true; return r.id; }) }).then(() => results.render(true)).catch(e => toast(e.message, true));

let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    for (;;) {
      const all = app.tabs.flatMap(t => t.runs.filter(live).map(r => [t, r]));
      if (!all.length) break;
      let got;
      try { got = (await api('run/status', { ids: all.map(([, r]) => r.id) })).runs; } catch { await new Promise(r => setTimeout(r, 2000)); continue; }
      const by = new Map(got.map(r => [r.id, r]));
      for (const [t, r] of all) {
        if (by.has(r.id)) Object.assign(r, by.get(r.id)); else r.state = 'lost';
        if (!live(r)) ended(t, r); else if (!t.pinned && r.state === 'running') t.cur = t.runs.indexOf(r);
      }
      app.refresh();
      await new Promise(r => setTimeout(r, 350));
    }
  } finally { polling = false; }
}
function ended(t, r) {
  if (r.state === 'failed') {
    if (!t.pinned) t.cur = t.runs.indexOf(r);
    const p = !t.model.isDisposed() && errorPos(t, r);
    if (p) { const w = t.model.getWordAtPosition(p); monaco.editor.setModelMarkers(t.model, 'run', [{ severity: monaco.MarkerSeverity.Error, message: r.error.message, startLineNumber: p.lineNumber, startColumn: p.column, endLineNumber: p.lineNumber, endColumn: w ? w.endColumn : p.column + 1 }]); }
    if (r.error?.login) app.setConn('bad');
  }
  if (r.state === 'finished' || (r.state === 'failed' && r.qid)) app.setConn('ok');
  if (t.runs.some(live) || r.state === 'skipped') return;
  if (t.id !== app.active || document.hidden) t.unseen = true;
  if (document.hidden && app.settings.notify && 'Notification' in window && Notification.permission === 'granted' && r.state !== 'cancelled') {
    const n = new Notification(`${t.title} ${r.state === 'finished' ? 'finished' : 'failed'}`, { body: r.state === 'finished' ? `${r.nrows.toLocaleString('en-IN')} rows` : r.error?.message.slice(0, 160) || '', icon: '/icon.svg' });
    n.onclick = () => { window.focus(); if (app.tabs.includes(t)) app.activate(t.id); n.close(); };
  }
  side.refresh('history');
}

// --- top bar
app.refresh = () => { drawTabs(); syncRun(); results.render(); document.title = (app.tabs.some(busy) ? '● ' : '') + APP; };
function syncRun() { const on = busy(tab()); $('#btn-stop').hidden = !on; $('#btn-run').hidden = on; $('#btn-run').disabled = starting; }
function syncTop() {
  const t = tab(), p = profile();
  $('#catalog').value = t.catalog; $('#schema').value = t.schema;
  $('#catalog').placeholder = p?.catalog || ''; $('#schema').placeholder = p?.schema || '';
  meta.catalog = (t.catalog || p?.catalog || '').toLowerCase(); meta.schema = t.schema || (t.catalog && t.catalog !== p?.catalog ? '' : p?.schema) || '';
  syncRun();
}
app.setConn = s => { if (app.conn === s) return; app.conn = s; drawConn(); if (s === 'ok') { loadNames(); lookAhead(); } };
function drawConn() {
  const p = profile();
  $('#conn').replaceChildren(h('span', { class: 'dot', style: { ok: 'background:var(--ok)', bad: 'background:var(--bad)' }[app.conn] || '' }), h('span', {}, p ? p.name + (p.readOnly ? ' (read only)' : '') : 'Set up connection'));
  $('#conn').title = p ? `${p.url}\n${{ ok: 'Connected', bad: 'Last attempt failed' }[app.conn] || 'Not used yet'}` : '';
}
async function loadNames() { await Promise.all([meta.loadTables().catch(() => {}), profile() && meta.loadFunctions().catch(() => {})]); side.refresh('tables'); }
app.connChanged = (load = true) => { meta.reset(); app.conn = ''; drawConn(); syncTop(); if (load) loadNames(); };
app.sourcesChanged = () => { meta.loadTables().catch(() => {}); side.refresh('base'); };
app.sideRefresh = side.refresh;
app.reload = async () => { app.settings = (await api('state')).settings; app.applySettings(); };
app.openSettings = openSettings;
app.askClaude = claude.send; app.aiChanged = claude.draw;

function wire() {
  const on = (id, f) => $(id).addEventListener('click', f);
  on('#btn-run', () => run()); on('#btn-stop', () => cancel(tab())); on('#btn-format', format); on('#btn-save', save); on('#btn-claude', () => claude.toggle()); on('#btn-settings', () => openSettings());
  on('#conn', e => {
    const ps = app.settings.profiles;
    if (app.remote) return toast('Change the connection on the computer the app runs on.');
    if (!ps.length) return openSettings('connections');
    menu(e.currentTarget, [...ps.map(p => [(p.id === app.settings.activeProfile ? '✓ ' : '') + p.name, async () => { app.settings = await api('settings', { activeProfile: p.id }); app.connChanged(); }]), ['Connection settings…', () => openSettings('connections')]]);
  });
  const names = async (kind, name, list) => { try { const l = await meta.get(kind, name); $(list).replaceChildren(...l.map(value => h('option', { value }))); } catch { /* suggestions only */ } };
  $('#catalog').addEventListener('focus', () => profile() && names('catalogs', '', '#dl-cat'));
  $('#schema').addEventListener('focus', () => profile() && meta.catalog && names('schemas', meta.catalog, '#dl-sch'));
  $('#catalog').addEventListener('change', e => { const t = tab(); t.catalog = e.target.value.trim(); t.schema = ''; syncTop(); saveTabs(); });
  $('#schema').addEventListener('change', e => { tab().schema = e.target.value.trim(); syncTop(); saveTabs(); });

  const doing = { run: () => run(), runAll: () => run(true), stop: () => busy(tab()) && cancel(tab()), format, save, newTab: () => app.openTab(), closeTab: () => closeTab(tab()), reopenTab: () => reopen(), nextTab: () => step(1), prevTab: () => step(-1), layout: () => app.setBeside(!app.beside()), side: () => side.toggle(), claude: () => claude.toggle(), settings: () => openSettings() };
  addEventListener('keydown', e => { // captured first, so the editor's own shortcuts don't get in the way
    if (document.querySelector('dialog[open]') || e.getModifierState?.('AltGraph')) return;
    const k = combo(e);
    if (!k) return;
    const go = /^Alt\+[1-9]$/.test(k) ? () => app.tabs[k.slice(4) - 1] && app.activate(app.tabs[k.slice(4) - 1].id) : doing[ACTIONS.find(a => keyFor(a[0]) === k)?.[0]];
    if (go) { e.preventDefault(); e.stopImmediatePropagation(); if (!e.repeat || /Tab/.test(ACTIONS.find(a => keyFor(a[0]) === k)?.[0] || '')) go(); }
  }, true);

  new ResizeObserver(() => $('#tabs .on')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })).observe($('#tabs'));

  // Panel sizes
  const sizes = { side: ['#side', 'width', 130, 600, 1], results: ['#results', 'height', 90, 2000, -1], claude: ['#claude', 'width', 260, 800, -1] };
  // Results below the query, or to its right when there is room. Each way keeps its own size.
  const panes = $('#panes'), wanted = () => localStorage.beside === '1', MIN = 560;
  app.beside = () => panes.classList.contains('beside');
  const lay = () => {
    const on = wanted() && panes.clientWidth >= MIN;
    if (on === app.beside()) return;
    panes.classList.toggle('beside', on);
    const bar = $('[data-split=results]'), el = $('#results');
    bar.classList.toggle('v', on); bar.classList.toggle('h', !on);
    el.style.width = el.style.height = '';
    const size = localStorage[on ? 'size-results-right' : 'size-results'];
    if (size) el.style[on ? 'width' : 'height'] = size;
    results.render(true);
  };
  app.setBeside = on => {
    localStorage.beside = on ? '1' : '0';
    lay();
    if (on && !app.beside()) toast('There is not enough room to the right. Make the window wider, or hide a side panel.');
  };
  for (const s of document.querySelectorAll('.split')) {
    const which = s.dataset.split, el = $(sizes[which][0]);
    if (localStorage['size-' + which]) el.style[sizes[which][1]] = localStorage['size-' + which];
    s.addEventListener('pointerdown', e => {
      const right = which === 'results' && app.beside(), [, dim, lo, hi, dir] = right ? ['', 'width', 240, 4000, -1] : sizes[which], key = 'size-' + which + (right ? '-right' : '');
      const from = dim === 'width' ? e.clientX : e.clientY, was = el.getBoundingClientRect()[dim], room = right ? panes.clientWidth - 222 : dim === 'width' ? innerWidth * 0.6 : $('#work').clientHeight - 130;
      s.setPointerCapture(e.pointerId); s.classList.add('drag');
      let hide = false;
      const move = m => { hide = s.dataset.split === 'side' && was + m.clientX - from < 80; el.style.opacity = hide ? '.4' : ''; el.style[dim] = Math.max(lo, Math.min(hi, room, was + dir * ((dim === 'width' ? m.clientX : m.clientY) - from))) + 'px'; };
      const up = () => { el.style.opacity = ''; if (hide) { el.style[dim] = localStorage[key] || ''; side.pin(false); s.classList.remove('drag'); s.removeEventListener('pointermove', move); return; } s.classList.remove('drag'); s.removeEventListener('pointermove', move); localStorage[key] = el.style[dim]; };
      s.addEventListener('pointermove', move); s.addEventListener('lostpointercapture', up, { once: true });
    });
  }
  new ResizeObserver(lay).observe(panes);
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', app.applySettings);
  document.addEventListener('visibilitychange', () => { if (document.hidden) { if (unsaved) flush(); } else if (tab()?.unseen) { tab().unseen = false; drawTabs(); } });
  addEventListener('pagehide', () => { // last chance: keepalive lets the request outlive the page
    if (unsaved) fetch('/api/tabs', { method: 'POST', keepalive: true, headers: { 'X-Studio-Token': $('meta[name=studio-token]').content, 'Content-Type': 'application/json' }, body: JSON.stringify(snapshot()) }).catch(() => {});
  });
}

// --- events from the server
let queue = Promise.resolve();
const oneAtATime = f => { queue = queue.then(f).catch(e => toast(e.message, true)); };
const on = {
  async login({ url, profile: id }) { // opened from a click, because Chrome blocks pages that open by themselves
    if (!/^https:\/\//.test(url || '')) return toast('Trino sent a sign-in address that is not secure, so it was not opened.', true);
    const go = await ask('Sign in to Trino', h('p', { id: 'login-wait' }, `${new URL(url).host} needs you to sign in. Your query continues once you have finished.`),
      [['Cancel', 'cancel'], ['Open sign-in page', () => { window.open(url, '_blank', 'noopener'); return 'open'; }, 'primary']]);
    if (go === 'cancel') api('login/cancel', { profile: id }).catch(() => {});
  },
  login_done(d) { $('#login-wait')?.closest('dialog').close(); if (d.ok) { app.setConn('ok'); toast('Signed in to Trino'); app.reload(); } else toast(d.error, true); },
  run_done(d) {
    const t = app.tabs.find(t => t.id === d.tab), r = t?.runs.find(r => r.id === d.id);
    if (r && /^\s*use\b/i.test(r.sql) && d.state === 'finished') { t.catalog = d.session.catalog || ''; t.schema = d.session.schema || ''; if (t.id === app.active) syncTop(); saveTabs(); }
  },
  propose(d) { oneAtATime(async () => { const t = app.tabs.find(t => t.id === d.tab); if (t && await claude.review(t, d.sql, d.note)) toast('Change accepted. Ctrl+Z undoes it.'); }); },
  open_tab(d) { app.openTab({ title: d.title, sql: d.sql }); toast(`${d.who || 'Claude'} opened ${d.title}`); },
  ask_run(d) {
    oneAtATime(async () => {
      const yes = await ask(`${d.who || 'Claude'} wants to run a query`, h('div', {}, h('p', {}, `It opens in a new tab and runs on ${profile()?.name || 'Trino'}.`), h('pre', { class: 'snip', style: 'max-height:300px' }, d.sql)), [["Don't run", null, 'plain'], ['Run it', 'yes', 'primary']]);
      let id = null;
      if (yes) { const t = app.openTab({ title: d.title, sql: d.sql }); id = (await app.start(t, statements(d.sql).map(s => ({ sql: s.sql, offset: s.start }))))?.pop() || null; }
      await api('ask/answer', { id: d.id, run: id });
    });
  },
  async sources() { await app.reload(); app.sourcesChanged(); redraw('queries'); },
  async ai(d) { await app.reload(); redraw('claude'); claude.draw(); toast(d.ok ? 'Signed in to OpenRouter. Now choose a model.' : d.error, !d.ok); },
  async google(d) { await app.reload(); redraw('queries'); toast(d.ok ? 'Signed in with Google' : d.error, !d.ok); },
};
/** The bar across the top while the server can't be reached. */
function offlineBar(on) {
  $('#offline')?.remove();
  if (on) document.body.prepend(h('div', { id: 'offline', role: 'alert' }, h('b', {}, 'Server offline. '), app.remote ? `${APP} was closed, or this device left the network. ` : `${APP} isn't running. Start it again from the Start menu or its icon. `, 'This page reconnects by itself, and your tabs stay as they are.'));
}
async function listen() {
  let after = 0, down = false;
  for (;;) {
    try {
      const r = await api('events', { after });
      after = r.seq;
      if (down) {
        const st = await api('state');
        await api('tabs', snapshot());
        if (st.build !== app.build) return location.reload(); // it was updated in the meantime
        down = false; offlineBar(false); toast(`${APP} is back`);
      }
      for (const e of r.events) try { on[e.kind]?.(e.data); } catch (x) { console.error(x); }
    } catch (e) {
      if (e.offline && !down && !app.stopped) { down = true; offlineBar(true); } else if (!e.offline) after = 0;
      await new Promise(r => setTimeout(r, down ? 1500 : 3000));
    }
  }
}

if (localStorage.toSheet != null) { localStorage['to-sheet'] = localStorage.toSheet; localStorage.removeItem('toSheet'); } // its name before 0.4

// --- start
async function boot() {
  const st = await api('state');
  if (!st.build) return outdated();
  Object.assign(app, { build: st.build, settings: st.settings, remote: !!st.remote, name: APP, bridge: st.bridge, version: st.version, repo: st.repo, email: st.email, startup: st.startup, shortcuts: st.shortcuts, os: st.os, launcher: st.launcher, secrets: st.secrets });
  document.body.classList.toggle('remote', app.remote);
  setup(monaco, () => app.settings);
  app.editor = monaco.editor.create($('#editor'), { ...app.editorOptions(), model: null, automaticLayout: true, fixedOverflowWidgets: true, useShadowDOM: false, quickSuggestions: { other: true, comments: false, strings: false }, suggest: { showWords: false, preview: false, localityBonus: false }, inlineSuggest: { enabled: true }, ariaLabel: 'SQL editor' });
  marks = app.editor.createDecorationsCollection();
  app.editor.onDidChangeCursorPosition(() => { if (app.editor.getModel()) { markStatement(); if (heldBack) checkSoon(); } });
  app.editor.onDidChangeModel(() => checkSoon());
  app.applySettings();
  for (const d of st.tabs?.tabs || []) {
    const t = makeTab(d);
    t.runs = (d.runs || []).map(id => ({ id, sql: '', state: 'waiting', stats: {}, columns: [] })); t.cur = d.cur || 0; t.view = d.view || 'rows';
    app.tabs.push(t);
  }
  const ids = app.tabs.flatMap(t => t.runs.map(r => r.id));
  if (ids.length) { // results from before a page reload are still on the server; after a restart they are gone
    const by = new Map((await api('run/status', { ids })).runs.map(r => [r.id, r]));
    for (const t of app.tabs) { t.runs = t.runs.filter(r => by.has(r.id)).map(r => Object.assign(r, by.get(r.id))); t.cur = Math.min(t.cur, Math.max(0, t.runs.length - 1)); }
  }
  wire(); side.init();
  if (app.tabs.length) app.activate(app.tabs.some(t => t.id === st.tabs.active) ? st.tabs.active : app.tabs[0].id); else app.openTab();
  if (localStorage.claude && !app.remote) claude.toggle(true);
  app.refresh(); poll(); listen(); loadNames();
  document.fonts.load('13px "JetBrains Mono Variable"').then(() => monaco.editor.remeasureFonts());
  if (!app.settings.profiles.length && !app.remote) openSettings('connections'); else if (location.hash === '#network') { history.replaceState(null, '', '/'); openSettings('network'); } else app.editor.focus();
}
/** A page of its own instead of the app. again: keep trying until the server answers. */
function screen(title, lines, buttons = [], again) {
  document.querySelectorAll('dialog').forEach(d => d.remove());
  document.body.replaceChildren(h('div', { class: 'screen' }, h('div', {}, h('img', { src: '/icon.svg', alt: '', width: 64, height: 64 }), h('h1', {}, title), lines.map(t => h('p', {}, t)), h('div', { class: 'btns', style: 'justify-content:center' }, buttons))));
  if (again) { const t = setInterval(async () => { try { await api('state'); clearInterval(t); location.reload(); } catch (e) { if (!e.offline) { clearInterval(t); location.reload(); } } }, 1500); }
}
const offline = () => screen('Server offline', [`${APP} isn't running. Start it from the Start menu, its desktop icon, or the file you downloaded.`, 'This page opens by itself once it is running.'], [], true);
app.showStopped = () => setTimeout(() => screen(`${APP} has stopped`, ['You can close this tab. If you start it again, this page opens by itself.'], [], true), 900);
/** An older copy is still running and answers for the newer page. */
const outdated = () => screen('Restart needed', [`${APP} was updated, but the older version is still running.`, 'Stop it here, then start it again. Running queries will be killed. Your tabs and saved queries are kept.'],
  [h('button', { class: 'primary', onclick: async () => { try { await api('quit'); } catch (e) { if (!e.offline) return screen('Restart needed', [`The older version can't be stopped from here. Close its window, or choose Quit on its icon by the clock, then start ${APP} again.`], [], false); } setTimeout(offline, 900); } }, 'Stop the older version')]);
boot().then(() => { if (isSecureContext && 'serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {}); })
  .catch(e => { console.error(e); if (e.offline) offline(); else screen(`${APP} couldn't start`, [e.message], [h('button', { class: 'primary', onclick: () => location.reload() }, 'Try again')]); });
