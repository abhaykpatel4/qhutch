// Google Sheet archive: chosen once in the setup, then one click adds a saved query as a new row.
import { h, api, toast, ask, num } from './lib.js';
import { app } from './state.js';

export const FROM = [['', 'Leave empty'], ['date', "Today's date"], ['title', 'Query name'], ['project', 'Project'], ['requester', 'Requested by'], ['notes', 'Notes'], ['text', 'Always this text…']];
export const ready = () => !!app.settings.sheetSetup?.tab;

/** Adds one saved query. Asks only when something is missing or this version is already there. */
export async function pushSaved(id, again = false) {
  const wait = toast('Adding to the sheet…', false, null, true);
  try {
    const r = await api('sheet/push', { id, again });
    wait.remove(); app.sideRefresh('saved');
    toast(`Added to ${r.tab}, row ${num(r.row)}`, false, ['Open', () => window.open(r.link, '_blank', 'noopener')]);
  } catch (e) {
    wait.remove();
    if (app.remote && e.code !== 'again') return toast(e.code ? `${e.message} Do this on the computer ${app.name} runs on.` : e.message, true);
    if (e.code === 'access') return void access();
    if (e.code === 'setup') { if (await setupSheet(ready() ? e.message : '', 'Save and add')) return pushSaved(id, again); return; }
    if (e.code === 'again') { if (await ask('Add it again?', h('p', {}, `${e.message} Adding it again makes a second row.`), [['Cancel', null], ['Add again', 'yes', 'primary']])) return pushSaved(id, true); return; }
    toast(e.message, true);
  }
}

/** Google sign-in with the right to add rows. True when it is already there. */
async function access(result) {
  const s = app.settings;
  if (s.googleSignedIn && s.googleCanWrite) return true;
  if (!s.googleSignedIn) {
    if (await ask('Connect Google Sheets first', h('p', {}, 'Sign in with Google in Settings, My queries. Then you can add queries to a sheet.'), [['Cancel', null], ['Open settings', 'go', 'primary']])) app.openSettings('queries');
    return false;
  }
  if (await ask(result ? 'Let the app make a sheet?' : 'Let the app add rows to your sheets?', h('div', {}, h('p', {}, 'So far it can only read them. Google will ask you to allow editing. ' + (result ? 'The app makes a new sheet for the result and leaves your other sheets alone.' : 'The app only ever inserts rows, and only when you ask it to.')),
    h('p', { class: 'soft' }, `When Google has confirmed, press ${result ? 'Open in Google Sheets' : 'Add to sheet'} again.`)), [['Cancel', null], ['Continue to Google', 'go', 'primary']])) {
    try { const r = await api('google/start', { write: true }); window.open(r.url, '_blank', 'noopener'); } catch (e) { toast(e.message, true); }
  }
  return false;
}

let making = false;
/** Puts a result into a new Google Sheet and opens it. Without a Google sign-in it offers to copy the rows and open an empty one. */
export async function resultToSheet(r, name, copyRows, whole) {
  if (making) return toast('A sheet is still being made.');
  if (!app.settings.googleSignedIn) {
    const max = app.settings.copyMax, what = await ask('Open in Google Sheets', h('div', {}, h('p', {}, 'The app can make the sheet for you once you sign in with Google in Settings, My queries.'),
      h('p', {}, `Or it copies ${r.nrows > max ? `the first ${num(max)} rows` : 'the rows'} and opens an empty sheet, where you paste them.`)),
    [['Cancel', null], ['Open settings', 'go'], ['Copy and open a sheet', 'copy', 'primary']]);
    if (what === 'go') app.openSettings('queries');
    if (what === 'copy' && await copyRows()) window.open('https://docs.google.com/spreadsheets/create', '_blank', 'noopener');
    return;
  }
  if (!await access(true) || !(r = await whole(r))) return; // sign-in first, before a query runs again for all rows
  if (!localStorage.sheetOk) {
    if (!await ask('Send these rows to Google?', h('div', {}, h('p', {}, `The other file types stay on this computer. This one uploads ${num(r.nrows)} ${r.nrows === 1 ? 'row' : 'rows'} to a new sheet in your Google Drive.`), h('p', { class: 'soft' }, 'Rows can hold customer details, so use it only for data that may be kept there. This is asked once.')),
      [['Cancel', null], ['Make the sheet', 'yes', 'primary']])) return;
    localStorage.sheetOk = '1';
  }
  making = true;
  const wait = toast(`Sending ${num(r.nrows)} rows to Google Sheets…`, false, null, true);
  try {
    const x = await api('sheet/result', { id: r.id, name }), w = window.open(x.link, '_blank'); // the browser blocks this when making it took long
    if (w) w.opener = null;
    toast(`Google Sheet made with ${num(x.rows)} rows.${x.cut ? ` ${num(x.cut)} very long values were shortened to fit.` : ''}`, false, ['Open', () => window.open(x.link, '_blank', 'noopener')], !w);
  } catch (e) { toast(e.message, true); } finally { wait.remove(); making = false; }
}

/** Choose the sheet, the tab and what goes into each column. Resolves true once saved. */
export async function setupSheet(why = '', label = 'Save') {
  if (!await access()) return false;
  return new Promise(done => {
    const s = app.settings, was = s.sheetSetup || {}, sheets = s.sources.filter(x => x.type === 'gsheet');
    let turn = 0, rows = [];
    const url = h('input', { value: was.url || s.pushUrl || sheets[0]?.url || '', placeholder: 'https://docs.google.com/spreadsheets/d/…', spellcheck: false, 'aria-label': 'Google Sheet link', onchange: () => loadTabs() });
    const known = sheets.length ? h('select', { 'aria-label': 'Sheet', onchange: e => { url.hidden = e.target.value !== ''; url.value = e.target.value; if (e.target.value) loadTabs(); else url.focus(); } },
      sheets.map(x => h('option', { value: x.url, selected: x.url === url.value }, x.name)), h('option', { value: '', selected: !sheets.some(x => x.url === url.value) }, 'Another sheet…')) : null;
    if (known) url.hidden = known.value !== '';
    const tab = h('select', { 'aria-label': 'Tab', onchange: () => loadLayout() }), cols = h('div'), state = h('p', { class: 'soft', role: 'status' });
    const save = h('button', { class: 'primary', disabled: true, onclick: () => go() }, label);
    const d = h('dialog', { 'aria-label': 'Google Sheet setup' }, h('div', { class: 'in', style: 'width:min(600px,90vw)' }, h('h2', {}, 'Set up your Google Sheet'),
      why ? h('p', { class: 'note' }, why) : null, h('p', {}, 'You do this once. After that, one click adds a query as a new row.'),
      h('div', { class: 'f' }, h('label', {}, 'Sheet'), h('div', {}, known, url), h('label', {}, 'Tab'), tab), cols, state,
      h('div', { class: 'btns' }, h('button', { class: 'plain', onclick: () => end(false) }, 'Cancel'), save)));
    const end = v => { done(v); d.close(); d.remove(); };
    d.addEventListener('close', () => { d.remove(); done(false); });
    document.body.append(d); d.showModal();
    const say = (t, bad) => { state.textContent = t; state.className = bad ? 'bad' : 'soft'; };

    async function loadTabs() {
      const me = ++turn; save.disabled = true; cols.replaceChildren(); tab.replaceChildren();
      if (!url.value.trim()) return say('Paste the link of your sheet.');
      say('Reading the sheet…');
      try {
        const r = await api('sheet/tabs', { url: url.value });
        if (me !== turn) return;
        const want = was.tab || s.pushTab;
        tab.replaceChildren(...r.tabs.map(t => h('option', { value: t.title, selected: t.title === want }, t.title)));
        await loadLayout();
      } catch (e) { if (me === turn) say(e.message, true); }
    }
    async function loadLayout() {
      const me = ++turn; save.disabled = true; cols.replaceChildren(); say('Reading its columns…');
      try {
        const lay = await api('sheet/layout', { url: url.value, tab: tab.value });
        if (me !== turn) return;
        const same = was.url === url.value && was.tab === tab.value ? was.fields : [];
        rows = lay.fields.map(f => {
          const old = same.find(x => x.name === f.name), text = h('input', { value: old?.text || '', placeholder: 'For example Me', 'aria-label': `Text for ${f.name}`, hidden: (old?.from ?? f.role) !== 'text' });
          const from = h('select', { 'aria-label': `What goes into ${f.name}`, onchange: () => { text.hidden = from.value !== 'text'; if (!text.hidden) text.focus(); } }, FROM.map(([v, l]) => h('option', { value: v, selected: v === (old ? old.from : f.role) }, l)));
          return { name: f.name, from, text };
        });
        cols.replaceChildren(h('h3', {}, 'What goes into each column'), h('div', { class: 'f' }, rows.flatMap(r => [h('label', {}, r.name), h('div', {}, r.from, r.text)]), h('label', {}, 'SQL column'), h('span', { class: 'soft' }, 'The query')));
        say(lay.kind === 'sections' ? `New rows go at the end of their project (${lay.projects.slice(0, 3).join(', ')}…). A new project starts at the bottom.` : lay.kind === 'project' ? 'New rows go at the bottom, with the Project column filled in.' : 'New rows go at the bottom.');
        save.disabled = false;
      } catch (e) { if (me === turn) say(e.message, true); }
    }
    async function go() {
      save.disabled = true; say('Saving…');
      try {
        app.settings = await api('sheet/setup', { url: url.value, tab: tab.value, fields: rows.map(r => ({ name: r.name, from: r.from.value, text: r.text.value })) });
        end(true);
      } catch (e) { say(e.message, true); save.disabled = false; }
    }
    loadTabs();
  });
}
