// Trino table archive: chosen once in the setup, then one click adds saved queries as new rows.
import { h, api, toast, ask, num } from './lib.js';
import { app, profile } from './state.js';
import { meta } from './sql.js';

export const FROM = [['', 'Leave empty'], ['sql', 'The SQL'], ['date', "Today's date"], ['title', 'Query name'], ['project', 'Project'], ['requester', 'Requested by'], ['notes', 'Notes'], ['text', 'Always this text…']];
export const tableReady = () => !!app.settings.tableSetup?.table;
export const short = () => app.settings.tableSetup.table.split('.').pop().replaceAll('"', '');
const quote = n => /^[a-z_]\w*$/.test(n) ? n : `"${n.replaceAll('"', '""')}"`;

/** Adds one or more saved queries, in a single statement. Asks only when something is missing or already there. */
export async function pushTable(ids, again = false) {
  const wait = toast('Adding to the table…', false, null, true);
  try {
    const r = await api('table/push', { ids, again });
    wait.remove(); app.sideRefresh('saved');
    toast(r.added ? `Added ${r.added === 1 ? 'the query' : `${num(r.added)} queries`} to ${short()}` : 'Everything is in the table already.');
    return true;
  } catch (e) {
    wait.remove();
    if (e.code === 'setup' && app.remote) return toast(`${e.message} Do this on the computer ${app.name} runs on.`, true), false;
    if (e.code === 'setup') return await setupTable(tableReady() ? e.message : '', 'Save and add') ? pushTable(ids, again) : false;
    if (e.code === 'again') return await ask('Add it again?', h('p', {}, `${e.message} Adding it again makes a second row.`), [['Cancel', null], ['Add again', 'yes', 'primary']]) ? pushTable(ids, true) : false;
    toast(e.message, true);
    return false;
  }
}

/** Choose the table and what goes into each column, or have it created. Resolves true once saved. */
export function setupTable(why = '', label = 'Save') {
  if (!profile()) { app.openSettings('connections'); return Promise.resolve(false); }
  return new Promise(done => {
    const was = app.settings.tableSetup || {}, list = app.settings.profiles, parts = (was.table || '').match(/"(?:[^"]|"")+"|[^.]+/g)?.map(p => p.replace(/^"|"$/g, '').replaceAll('""', '"')) || [];
    let turn = 0, rows = [], sql = null;
    const reset = () => { turn++; rows = []; sql = null; cols.replaceChildren(); save.hidden = true; look.hidden = false; say(''); };
    const p0 = list.find(p => p.id === was.profile) || profile();
    const conn = h('select', { 'aria-label': 'Connection', onchange: reset }, list.map(p => h('option', { value: p.id, selected: p.id === p0.id }, p.name)));
    const box = (name, value, holder, dl) => h('input', { value, placeholder: holder, 'aria-label': name, spellcheck: false, list: dl, oninput: reset, onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); check(); } } });
    const cat = box('Catalog', parts[0] || p0.catalog || '', 'For example hive', null), names = h('datalist', { id: 'dl-tsch' }), sch = box('Schema', parts[1] || p0.schema || '', 'A schema you can write to', 'dl-tsch'), tbl = box('Table', parts[2] || 'qhutch_queries', '', null);
    const cols = h('div'), state = h('p', { class: 'soft', role: 'status' }), look = h('button', { class: 'primary', onclick: () => check() }, 'Check the table'), save = h('button', { class: 'primary', hidden: true, onclick: () => go() }, label);
    const d = h('dialog', { 'aria-label': 'Trino table setup' }, h('div', { class: 'in', style: 'width:min(600px,90vw);max-height:86vh;overflow:auto' }, h('h2', {}, 'Set up your Trino table'),
      why ? h('p', { class: 'note' }, why) : null, h('p', {}, 'You do this once. After that, one click adds a query as a new row.'),
      h('div', { class: 'f' }, list.length > 1 ? [h('label', {}, 'Connection'), conn] : null, h('label', {}, 'Catalog'), cat, h('label', {}, 'Schema'), h('div', {}, sch, names), h('label', {}, 'Table'), h('div', {}, tbl, h('small', {}, 'An existing table, or a new name to create one.'))), cols, state,
      h('div', { class: 'btns' }, h('button', { class: 'plain', onclick: () => end(false) }, 'Cancel'), look, save)));
    const end = v => { done(v); d.close(); d.remove(); };
    d.addEventListener('close', () => { d.remove(); done(false); });
    document.body.append(d); d.showModal(); (sch.value ? tbl : sch).focus();
    const say = (t, bad) => { state.textContent = t; state.className = bad ? 'bad' : 'soft'; };
    const name = () => [cat, sch, tbl].map(i => quote(i.value.trim())).join('.');
    if (cat.value) meta.get('schemas', cat.value.trim(), { interactive: true }).then(x => names.replaceChildren(...x.map(value => h('option', { value })))).catch(() => {});

    async function check() {
      const me = ++turn;
      if (![cat, sch, tbl].every(i => i.value.trim())) return say('Fill in the catalog, the schema and the table.', true);
      say('Looking at the table…'); look.disabled = true;
      try {
        const r = await api('table/look', { profile: conn.value, table: name() });
        if (me !== turn) return;
        if (r.columns) map(r.columns); else offer(r.create);
      } catch (e) { if (me === turn) say(e.message, true); } finally { look.disabled = false; }
    }
    function offer(create) {
      sql = create; look.hidden = true;
      const make = h('button', { class: 'primary', onclick: async () => {
        make.disabled = true; say('Creating the table…');
        const me = turn;
        try { const r = await api('table/create', { profile: conn.value, table: name(), sql }); if (me === turn) { map(r.columns); say('The table is ready.'); } } catch (e) { say(e.message, true); make.disabled = false; }
      } }, 'Create this table');
      cols.replaceChildren(h('h3', {}, 'This table does not exist yet'), h('p', {}, 'It can be created for you with this statement:'), h('pre', { class: 'snip' }, create), make);
      say('');
    }
    function map(list) {
      const same = was.table === name() ? was.fields : [];
      rows = list.map(c => {
        const old = same.find(x => x.name === c.name), from0 = old ? old.from : c.guess, text = h('input', { value: old?.text || '', placeholder: 'For example Me', 'aria-label': `Text for ${c.name}`, hidden: from0 !== 'text' });
        const from = h('select', { 'aria-label': `What goes into ${c.name}`, onchange: () => { text.hidden = from.value !== 'text'; if (!text.hidden) text.focus(); } }, FROM.map(([v, l]) => h('option', { value: v, selected: v === from0 }, l)));
        return { name: c.name, type: c.type, from, text };
      });
      cols.replaceChildren(h('h3', {}, 'What goes into each column'), h('div', { class: 'f' }, rows.flatMap(r => [h('label', {}, r.name, h('small', {}, r.type)), h('div', {}, r.from, r.text)])));
      look.hidden = true; save.hidden = false; say('Each query is added as a new row.');
    }
    async function go() {
      save.disabled = true; say('Saving…');
      try {
        app.settings = await api('table/setup', { profile: conn.value, table: name(), fields: rows.map(r => ({ name: r.name, from: r.from.value, text: r.text.value })) });
        end(true);
      } catch (e) { say(e.message, true); save.disabled = false; }
    }
  });
}
