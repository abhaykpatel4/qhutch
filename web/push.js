// "Add to Google Sheet": the form is built from the columns the chosen tab already has.
import { h, api, toast, ask, num } from './lib.js';
import { app } from './state.js';

const today = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };

export async function pushQuery({ sql, title = '', project = '', notes = '', savedId = null, pushed = null }) {
  const s = app.settings, sheets = s.sources.filter(x => x.type === 'gsheet');
  if (!sql.trim()) return toast('There is no SQL to add.');
  if (!s.googleSignedIn) {
    if (await ask('Connect Google Sheets first', h('p', {}, 'Sign in with Google in Settings, Query base. Then you can add queries to a sheet from here.'), [['Cancel', null], ['Open settings', 'go', 'primary']])) app.openSettings('base');
    return;
  }
  if (!s.googleCanWrite) {
    if (await ask('Let the app add rows to your sheets?', h('div', {}, h('p', {}, 'So far it can only read them. Google will ask you to allow editing. The app only ever inserts rows, and only when you press Add.'),
      h('p', { class: 'soft' }, 'When Google has confirmed, choose Add to sheet again.')), [['Cancel', null], ['Continue to Google', () => 'go', 'primary']])) {
      try { const r = await api('google/start', { write: true }); window.open(r.url, '_blank', 'noopener'); } catch (e) { toast(e.message, true); }
    }
    return;
  }
  let lay = null, turn = 0;
  const url = h('input', { value: s.pushUrl || sheets[0]?.url || '', placeholder: 'https://docs.google.com/spreadsheets/d/…', spellcheck: false, 'aria-label': 'Google Sheet link', onchange: () => loadTabs() });
  const known = sheets.length ? h('select', { 'aria-label': 'Sheet', onchange: e => { url.hidden = e.target.value !== ''; url.value = e.target.value; if (e.target.value) loadTabs(); else url.focus(); } },
    sheets.map(x => h('option', { value: x.url, selected: x.url === url.value }, x.name)), h('option', { value: '', selected: !sheets.some(x => x.url === url.value) }, 'Another sheet…')) : null;
  if (known) url.hidden = known.value !== '';
  const tab = h('select', { 'aria-label': 'Tab', onchange: () => loadLayout() }), form = h('div', { class: 'f' }), state = h('p', { class: 'soft', role: 'status' });
  const where = h('div', { class: 'f' }, h('label', {}, 'Sheet'), h('div', {}, known, url), h('label', {}, 'Tab'), tab);
  const add = h('button', { class: 'primary', disabled: true, onclick: () => go() }, 'Add');
  const d = h('dialog', { 'aria-label': 'Add to Google Sheet' }, h('div', { class: 'in', style: 'width:min(560px,90vw)' }, h('h2', {}, 'Add to Google Sheet'),
    pushed ? h('p', { class: 'note' }, `Already added to ${pushed.tab} on ${new Date(pushed.ts * 1000).toLocaleDateString('en-IN')}. This adds another row.`) : null,
    where, form, state, h('div', { class: 'btns' }, h('button', { class: 'plain', onclick: () => close() }, 'Cancel'), add)));
  const close = () => { d.close(); d.remove(); };
  d.addEventListener('close', () => d.remove());
  document.body.append(d); d.showModal();
  const say = (t, bad) => { state.textContent = t; state.className = bad ? 'bad' : 'soft'; };

  async function loadTabs() {
    const me = ++turn; add.disabled = true; form.replaceChildren(); tab.replaceChildren();
    if (!url.value.trim()) return say('Paste the link of the sheet to add to.');
    say('Reading the sheet…');
    try {
      const r = await api('sheet/tabs', { url: url.value });
      if (me !== turn) return;
      tab.replaceChildren(...r.tabs.map(t => h('option', { value: t.title, selected: t.title === s.pushTab }, t.title)));
      await loadLayout();
    } catch (e) { if (me === turn) say(e.message, true); }
  }
  async function loadLayout() {
    const me = ++turn; add.disabled = true; form.replaceChildren(); say('Reading its columns…');
    try {
      const r = await api('sheet/layout', { url: url.value, tab: tab.value });
      if (me !== turn) return;
      lay = r; draw();
    } catch (e) { if (me === turn) { lay = null; say(e.message, true); } }
  }
  let proj, newTab, inputs;
  function draw() {
    inputs = new Map();
    const guess = { date: today(), title, notes };
    const rows = [];
    if (lay.kind !== 'log') {
      proj = h('input', { value: lay.projects.find(p => p.toLowerCase() === project.toLowerCase()) || project, list: 'dl-proj', placeholder: 'Choose or type a new one', spellcheck: false, oninput: tell });
      rows.push(h('label', {}, 'Project'), h('div', {}, proj, h('datalist', { id: 'dl-proj' }, lay.projects.map(value => h('option', { value })))));
    } else proj = null;
    for (const f of lay.fields) { const i = h('input', { value: guess[f.role] || '', 'aria-label': f.name }); inputs.set(f.col, i); rows.push(h('label', {}, f.name), i); }
    newTab = h('input', { type: 'checkbox', onchange: tell });
    rows.push(h('span'), h('label', { class: 'check' }, newTab, h('span', {}, 'Put it in a new tab named after the project', h('small', { class: 'soft', style: 'display:block' }, `With the same columns as ${tab.value}.`))));
    if (lay.kind === 'log') rows.splice(-2);
    form.replaceChildren(...rows);
    add.disabled = false; tell();
  }
  function tell() {
    const p = proj?.value.trim();
    say(lay.kind === 'log' ? 'Goes in a new row at the end of the tab.' : newTab.checked ? (p ? `Makes a tab called ${p}.` : 'Type a project name for the new tab.')
      : !p ? 'No project: goes at the end of the tab.' : lay.projects.includes(p) ? (lay.kind === 'sections' ? `Goes at the end of ${p}, before the next project.` : `Goes at the end of the tab, under project ${p}.`) : `Starts a new project, ${p}, at the end of the tab.`);
  }
  async function go() {
    const p = proj?.value.trim() || '', nt = newTab?.checked && proj;
    if (nt && !p) return tell();
    add.disabled = true; say('Adding…');
    try {
      const r = await api('sheet/push', { url: url.value, tab: tab.value, newTab: nt ? p : null, project: p, savedId, sql, values: Object.fromEntries([...inputs].map(([c, i]) => [c, i.value])) });
      s.pushUrl = url.value; s.pushTab = r.tab;
      close(); app.sideRefresh('saved');
      toast(`Added to ${r.tab}, row ${num(r.row)}`, false, ['Open', () => window.open(r.link, '_blank', 'noopener')]);
    } catch (e) { say(e.message, true); add.disabled = false; }
  }
  loadTabs();
}
