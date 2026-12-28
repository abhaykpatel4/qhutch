// Settings dialog.
import { h, api, toast, ask, num, copy, APP } from './lib.js';
import { app, ACTIONS, CAPS, THEMES, keyFor, combo, live } from './state.js';
import { FROM, setupSheet } from './push.js';
import { FROM as TFROM, setupTable, pushTable } from './table.js';

const PAGES = [['connections', 'Connections', connections], ['editor', 'Editor', editor], ['safety', 'Safety', safety], ['keys', 'Shortcuts', keys], ['queries', 'My queries', queries], ['claude', 'AI & MCP', aiPage], ['network', 'Network', network], ['start', 'Start and stop', start], ['about', 'About', about]];
const FRESH = { name: '', url: '', user: '', auth: 'password', catalog: '', schema: '', timezone: '', source: '', sessionProps: '', caFile: '', verifyTls: true, readOnly: false };
const REMOTE = ['editor', 'about']; // what makes sense on another device
const pages = () => app.remote ? PAGES.filter(p => REMOTE.includes(p[0])) : PAGES;
const KEPT = { windows: 'Encrypted for your Windows user on this computer.', keychain: 'Encrypted, with the key in your Mac Keychain.', file: 'Kept in your home folder, readable only by your user. It is not encrypted.' };
let dlg = null, page = 'connections', body, nav;

export function openSettings(p) {
  if (p) page = p;
  if (dlg) return draw();
  nav = h('nav', { role: 'tablist' }); body = h('div', { class: 'page' });
  dlg = h('dialog', { class: 'wide', 'aria-label': 'Settings' }, h('div', { class: 'dhead' }, h('h2', {}, 'Settings'), h('button', { class: 'plain', onclick: () => dlg.close() }, 'Close')), h('div', { class: 'set' }, nav, body));
  dlg.addEventListener('close', () => { dlg.remove(); dlg = null; app.refresh(); });
  document.body.append(dlg);
  dlg.showModal();
  draw();
}
export const redraw = p => { if (dlg && page === p) draw(); };
function draw() {
  if (!pages().some(p => p[0] === page)) page = 'editor';
  nav.replaceChildren(...pages().map(([id, label]) => h('button', { role: 'tab', 'aria-selected': String(id === page), onclick: () => { page = id; draw(); } }, label)));
  body.scrollTop = 0;
  body.replaceChildren(...PAGES.find(p => p[0] === page)[2]().flat().filter(Boolean));
}

let n = 0;
const field = (label, input, hint) => { input.id ||= 'f' + ++n; return [h('label', { for: input.id }, label), h('div', {}, input, hint ? h('small', {}, hint) : null)]; };
const pick = (opts, val, on) => h('select', { onchange: e => on?.(e.target.value) }, opts.map(([v, l]) => h('option', { value: v, selected: String(v) === String(val) }, l)));
const check = (label, val, on, hint) => h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !!val, onchange: e => on?.(e.target.checked) }), h('span', {}, label, hint ? h('small', { class: 'soft', style: 'display:block' }, hint) : null));
const put = async patch => { try { app.settings = await api('settings', patch); app.applySettings(); } catch (e) { toast(e.message, true); } };
const busy = async (btn, label, f) => { const was = btn.textContent; btn.disabled = true; btn.textContent = label; try { return await f(); } finally { btn.disabled = false; btn.textContent = was; } };

// --- connections
let editing;
function connections() {
  const ps = app.settings.profiles;
  if (editing !== null && !ps.some(p => p.id === editing)) editing = app.settings.activeProfile || null;
  const p = { ...(ps.find(x => x.id === editing) || FRESH) }, isNew = !p.id;
  const inp = (k, o = {}) => h('input', { value: p[k] || '', spellcheck: false, autocomplete: 'off', ...o });
  const f = { name: inp('name', { placeholder: 'For example Production' }), url: inp('url', { placeholder: 'https://trino.example.com' }), user: inp('user'), catalog: inp('catalog', { placeholder: 'For example hive' }), schema: inp('schema', { placeholder: 'None' }),
    timezone: inp('timezone', { placeholder: 'Server default' }), source: inp('source', { placeholder: APP.toLowerCase() }), caFile: inp('caFile', { placeholder: 'Only if the certificate is not trusted' }) };
  const secret = h('input', { type: 'password', autocomplete: 'new-password', placeholder: p.hasSecret ? 'Saved. Type to replace it.' : '' });
  const props = h('textarea', { value: p.sessionProps || '', placeholder: 'query_max_run_time=30m', spellcheck: false });
  const verify = check('Check the server certificate', p.verifyTls !== false), ro = check('Read only', p.readOnly, null, 'Blocks anything that changes data or tables.');
  const out = h('p', { role: 'status', style: 'white-space:pre-wrap' });
  const pw = h('div', { style: 'display:contents' });
  const auth = pick([['password', 'User ID and password'], ['browser', 'Google / company sign-in in the browser'], ['jwt', 'Access token'], ['none', 'None']], p.auth || 'password', () => secrets());
  const secrets = () => pw.replaceChildren(...(['password', 'jwt'].includes(auth.value) ? field(auth.value === 'jwt' ? 'Token' : 'Password', secret, KEPT[app.secrets])
    : auth.value === 'browser' ? [h('span'), h('div', { class: 'soft' }, p.signedIn ? h('span', {}, 'Signed in. ', h('button', { class: 'link', type: 'button', onclick: async () => { await api('profile/signout', { id: p.id }); await app.reload(); draw(); } }, 'Sign out')) : 'Trino opens a sign-in page the first time you connect. Leave User ID empty unless told otherwise.')] : []));
  secrets();
  const save = async (e, test) => {
    e.preventDefault();
    const btn = e.submitter || e.currentTarget;
    await busy(btn, test ? 'Connecting…' : 'Saving…', async () => {
      out.className = ''; out.textContent = '';
      try {
        const v = Object.fromEntries(Object.entries(f).map(([k, i]) => [k, i.value.trim()]));
        const r = await api('profile/save', { profile: { ...p, ...v, id: p.id, auth: auth.value, sessionProps: props.value, verifyTls: verify.firstChild.checked, readOnly: ro.firstChild.checked }, secret: secret.value || undefined });
        app.settings = r.settings; editing = p.id = r.id; secret.value = '';
        app.connChanged(false); // one login attempt only, so a mistyped password can't lock the account
        const t = await api('profile/test', { id: r.id });
        out.className = 'ok'; out.textContent = `Connected to Trino ${t.version}${t.user ? ' as ' + t.user : ''}.`;
        app.setConn('ok');
      } catch (x) { app.setConn('bad'); out.className = 'bad'; out.textContent = x.message; }
    });
  };
  const form = h('form', { onsubmit: e => save(e, true) }, h('div', { class: 'f' },
    field('Name', f.name), field('Address', f.url), field('Sign-in', auth), field('User ID', f.user), pw, field('Default catalog', f.catalog), field('Default schema', f.schema)),
  h('div', { class: 'f' }, h('span'), ro),
  h('details', {}, h('summary', { class: 'soft', style: 'cursor:pointer' }, 'More options'), h('div', { class: 'f' },
    field('Source name', f.source, 'Sent to Trino with every query.'), field('Time zone', f.timezone, 'For example Asia/Kolkata.'), field('Session properties', props, 'One per line, as name=value.'), field('CA file', f.caFile), h('span'), verify)),
  out, h('div', { class: 'row' }, h('button', { class: 'primary', type: 'submit' }, 'Save and connect'),
    isNew ? null : h('button', { class: 'plain', type: 'button', onclick: async () => {
      if (!await ask('Delete this connection?', h('p', {}, `"${p.name}" and its saved password will be removed from this computer.`), [['Cancel', null], ['Delete', 'yes', 'primary']])) return;
      app.settings = await api('profile/delete', { id: p.id }); editing = undefined; app.connChanged(); draw();
    } }, 'Delete')));
  return [h('h3', {}, isNew ? 'New connection' : 'Connection'),
    ps.length ? h('div', { class: 'row' }, ps.map(x => h('button', { class: 'plain', 'aria-pressed': String(x.id === p.id), style: x.id === p.id ? 'background:var(--sel)' : '', onclick: () => { editing = x.id; draw(); } }, x.name)), h('button', { class: 'plain', onclick: () => { editing = null; draw(); } }, 'Add connection')) : null, form];
}

// --- editor
function editor() {
  const s = app.settings;
  return [h('h3', {}, 'Editor'), h('div', { class: 'f' },
    field('Theme', pick(Object.entries(THEMES).map(([id, [label]]) => [id, label]), s.theme, v => put({ theme: v }))),
    field('Text size', pick([11, 12, 13, 14, 15, 16, 18, 20].map(x => [x, x]), s.fontSize, v => put({ fontSize: +v }))),
    h('span'), check('Suggest the next line as grey text', s.ghostText, v => put({ ghostText: v }), 'Learned from your own queries. Press Tab to accept.'),
    h('span'), check('Underline mistakes while typing', s.lint, v => put({ lint: v }), 'Finds missing brackets, stray commas, misspelt keywords and similar. It works on this computer without asking Trino, so it cannot check table or column names.'),
    h('span'), check('Notify me when a query finishes in the background', s.notify, async v => { if (v && 'Notification' in window && Notification.permission !== 'granted') await Notification.requestPermission(); put({ notify: v }); }, 'Notification' in window && Notification.permission !== 'granted' ? 'Chrome has not been given permission yet. Turn this off and on to allow it.' : ''),
    app.remote ? null : field('Schemas to load', h('textarea', { value: s.favouriteSchemas, placeholder: 'hive.sales\nhive.marketing', spellcheck: false, onchange: e => put({ favouriteSchemas: e.target.value }) }), 'One per line. Their table names are ready as you type.')),
  app.remote ? null : [h('h3', {}, 'Results'), h('div', { class: 'f' }, field('Rows to fetch', pick(CAPS, s.rowCap, async v => { await put({ rowCap: +v }); app.capChanged(); }), 'A query stops on the cluster once it has this many rows. The Fetch box next to Run changes it until you reload the page.'),
    field('Rows to copy', pick([1000, 5000, 10000, 25000, 50000].map(n => [n, num(n) + ' rows']), s.copyMax, v => put({ copyMax: +v })), 'The most the Copy button takes. Larger copies can slow the browser down.'))],
  app.remote ? null : [h('h3', {}, 'Table names'), h('p', {}, 'Table and column names are remembered for 7 days.'),
  h('button', { class: 'plain', onclick: async () => { await api('meta/clear'); app.connChanged(); toast('Names will load again from Trino.'); } }, 'Forget and reload')]].flat();
}
function safety() {
  const s = app.settings;
  return [h('h3', {}, 'Before a query runs'), h('div', { class: 'f' },
    h('span'), check('Ask before DROP, DELETE and similar', s.confirmDestructive, v => put({ confirmDestructive: v })),
    h('span'), check('Warn when a partition filter is missing', s.partitionGuard, v => put({ partitionGuard: v })),
    field('Partition columns', h('input', { value: s.partitionColumns, spellcheck: false, onchange: e => put({ partitionColumns: e.target.value }) }), "Separated by commas. Used where Trino doesn't mark the partition itself, such as views.")),
  h('h3', {}, 'History'), h('p', {}, 'Your past runs stay on this computer and feed your suggestions.'),
  h('button', { class: 'plain', onclick: async () => { if (await ask('Clear all history?', h('p', {}, 'This cannot be undone. Saved queries and imported queries stay.'), [['Cancel', null], ['Clear history', 'yes', 'primary']])) { await api('history/clear'); toast('History cleared'); app.sideRefresh('history'); } } }, 'Clear history')];
}

// --- shortcuts
const RESERVED = ['Ctrl+T', 'Ctrl+N', 'Ctrl+W', 'Ctrl+Shift+N', 'Ctrl+Shift+T', 'Ctrl+Shift+W', 'Ctrl+Tab', 'Ctrl+Shift+Tab', 'Alt+F4'];
function keys() {
  const set = (id, k) => { const all = { ...app.settings.keys }; if (k) all[id] = k; else delete all[id]; return put({ keys: all }).then(draw); };
  return [h('h3', {}, 'Shortcuts'), h('p', {}, 'Press Change, then the new keys. Alt+1 to Alt+9 go straight to a tab.'), h('div', { class: 'f' }, ACTIONS.map(([id, label, def]) => {
    const shown = h('kbd', {}, keyFor(id));
    const btn = h('button', { class: 'plain', onclick: () => {
      btn.textContent = 'Press keys…'; btn.focus();
      const stop = () => { removeEventListener('keydown', on, true); btn.removeEventListener('blur', cancel); };
      const cancel = () => { stop(); btn.textContent = 'Change'; };
      const on = e => {
        e.preventDefault(); e.stopImmediatePropagation();
        if (e.key === 'Escape') return cancel();
        const k = combo(e);
        if (!k) return;
        if (!/Ctrl|Alt/.test(k) && !/^(Shift\+)?F\d+$/.test(k)) return toast('Include Ctrl or Alt, or use a function key.', true);
        if (RESERVED.includes(k)) return toast(`Chrome keeps ${k} for itself. Choose another.`, true);
        const other = ACTIONS.find(a => a[0] !== id && keyFor(a[0]) === k);
        if (other) return toast(`${k} is already used for "${other[1]}".`, true);
        stop(); set(id, k);
      };
      addEventListener('keydown', on, true); btn.addEventListener('blur', cancel);
    } }, 'Change');
    return [h('span', {}, label), h('div', { class: 'row' }, shown, btn, keyFor(id) !== def ? h('button', { class: 'link', onclick: () => set(id, null) }, `Reset to ${def}`) : null)];
  }))];
}

// --- query base
const ago = ts => ts ? new Date(ts * 1000).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : 'never';
/** Past queries, both ways: reading them in, and saving new ones out. */
function queries() {
  const s = app.settings, took = r => { app.settings = r; app.sourcesChanged(); draw(); };
  const url = h('input', { placeholder: 'https://docs.google.com/spreadsheets/d/…', spellcheck: false }), name = h('input'), tabs = h('input', { placeholder: 'All tabs' }), sql = h('input', { placeholder: 'Find SQL in any column' }), title = h('input', { placeholder: 'Nearest text' });
  const file = h('input', { type: 'file', accept: '.xlsx,.xlsm,.csv,.tsv,.sql,.txt', hidden: true, onchange: async e => {
    const x = e.target.files[0]; if (!x) return;
    try { const r = await api('import', x, { 'X-File-Name': encodeURIComponent(x.name) }); toast(`Imported ${num(r.count)} queries from ${x.name}`); took(r.settings); } catch (er) { toast(er.message, true); }
  } });
  const cid = h('input', { value: s.googleClientId, spellcheck: false }), csec = h('input', { type: 'password', autocomplete: 'new-password', placeholder: s.hasGoogleSecret ? 'Saved. Type to replace it.' : '' });
  const run = (btn, label, f) => busy(btn, label, f).catch(e => toast(e.message, true));
  const google = async (b = {}) => { const r = await api('google/start', b); window.open(r.url, '_blank', 'noopener'); };
  const spare = s.sheetSetup?.url && !s.sources.some(x => x.url === s.sheetSetup.url);
  return [h('h3', {}, 'Google sign-in'),
    s.googleSignedIn ? h('div', { class: 'row' }, h('span', { class: 'ok' }, s.googleCanWrite ? 'Signed in. Can read sheets and add rows.' : 'Signed in. Can only read sheets.'), s.googleCanWrite ? null : h('button', { class: 'plain', onclick: e => run(e.currentTarget, 'Opening Google…', () => google({ write: true })) }, 'Allow adding rows'), h('button', { class: 'plain', onclick: async () => took(await api('google/signout')) }, 'Sign out'))
      : h('details', {}, h('summary', { style: 'cursor:pointer' }, 'Needed for private sheets, to add queries to a sheet and to open results in a new one'), h('p', { style: 'margin-top:8px' }, 'It uses a Google client of type "Desktop app" with the Sheets API turned on.'),
        h('div', { class: 'f' }, field('Client ID', cid), field('Client secret', csec)), h('button', { class: 'plain', onclick: e => run(e.currentTarget, 'Opening Google…', () => google({ clientId: cid.value, clientSecret: csec.value })) }, 'Sign in with Google')),
    h('h3', {}, 'Bring queries in'), h('p', {}, 'Joins, filters and next lines are suggested from your past queries. They are read on this computer, without AI.'),
    s.sources.length ? s.sources.map(x => h('div', { class: 'card' }, h('div', { class: 'row' }, h('b', {}, x.name), x.type === 'gsheet' ? h('button', { class: 'plain', onclick: e => run(e.currentTarget, 'Syncing…', async () => took(await api('source/sync', { id: x.id }))) }, 'Sync now') : null,
      h('button', { class: 'plain', onclick: async e => { const b = e.currentTarget; if (await ask('Remove this source?', h('p', {}, `The queries from "${x.name}" will no longer be suggested. The original stays as it is.`), [['Cancel', null], ['Remove', 'yes', 'primary']])) run(b, 'Removing…', async () => took(await api('source/delete', { id: x.id }))); } }, 'Remove')),
    h('div', { class: x.error ? 'bad' : 'soft' }, x.error || `${num(x.count || 0)} queries, updated ${ago(x.synced)}`))) : h('p', { class: 'soft' }, 'Nothing added yet.'),
    spare ? h('p', { class: 'note' }, 'The sheet you save to is not read for suggestions yet.', h('button', { class: 'link', onclick: e => run(e.currentTarget, 'Reading the sheet…', async () => took(await api('source/add', { url: s.sheetSetup.url, name: '', tabs: '', sqlCol: '', titleCol: '' }))) }, 'Read it too')) : null,
    file, h('div', { class: 'row' }, h('button', { class: 'plain', onclick: () => file.click() }, 'Import a file'), h('small', { class: 'soft' }, 'Excel, CSV or .sql. The same file name again replaces it.')),
    h('details', { open: !s.sources.length, style: 'margin-top:10px' }, h('summary', { style: 'cursor:pointer' }, 'Add a Google Sheet'), h('div', { class: 'f' }, field('Link', url), field('Name', name), field('Tabs', tabs, 'Separated by commas.'), field('SQL column', sql, 'Leave empty when queries spill into neighbouring columns.'), field('Title column', title)),
      h('button', { class: 'primary', onclick: e => run(e.currentTarget, 'Reading the sheet…', async () => took(await api('source/add', { url: url.value, name: name.value.trim(), tabs: tabs.value.trim(), sqlCol: sql.value.trim(), titleCol: title.value.trim() }))) }, 'Add sheet')),
    h('h3', {}, 'Save queries out'), h('p', {}, 'Saved queries can be added to your own archive with one click, each time as a new row. Changing or deleting a query here never touches the archive. You can use both.'),
    archive(s.sheetSetup?.tab, 'Google Sheet', s.sheetSetup, FROM, () => [h('b', {}, s.sources.find(x => x.url === s.sheetSetup.url)?.name || 'Google Sheet'), ', tab ', h('b', {}, s.sheetSetup.tab), ' ', h('a', { href: s.sheetSetup.url, target: '_blank', rel: 'noreferrer' }, 'Open')], setupSheet, 'sheet/setup'),
    archive(s.tableSetup?.table, 'Trino table', s.tableSetup, TFROM, () => [h('b', {}, s.tableSetup.table), ` on ${s.profiles.find(p => p.id === s.tableSetup.profile)?.name || 'a removed connection'}`], setupTable, 'table/setup',
      h('button', { class: 'plain', title: 'Adds them in one statement. Queries already there are skipped.', onclick: e => run(e.currentTarget, 'Adding…', async () => { const { items } = await api('saved'); if (!items.length) return toast('There are no saved queries yet.'); if (await ask('Add all saved queries?', h('p', {}, `Your ${num(items.length)} saved queries go into the table in one go. Those already there are skipped.`), [['Cancel', null], ['Add', 'yes', 'primary']])) await pushTable(items.map(x => x.id)); }) }, 'Add all saved queries'))].flat();
}
/** One place queries are saved to: what it is, what goes where, and the buttons to change or forget it. */
function archive(on, kind, x, from, where, setup, call, extra) {
  const label = f => f.from === 'text' ? `"${f.text}"` : from.find(o => o[0] === f.from)?.[1];
  return h('div', { class: 'card' }, h('div', { class: 'row' }, h('b', {}, kind), h('button', { class: on ? 'plain' : 'primary', onclick: async () => { if (await setup()) { toast('Saved. One click now adds a query.'); draw(); } } }, on ? 'Change' : 'Set up'),
    on ? h('button', { class: 'plain', onclick: async () => { try { app.settings = await api(call, {}); app.sideRefresh('saved'); draw(); } catch (e) { toast(e.message, true); } } }, 'Forget') : null),
    on ? [h('p', { style: 'margin:6px 0' }, where()), h('details', {}, h('summary', { class: 'soft', style: 'cursor:pointer' }, 'What goes into each column'), h('div', { class: 'f' }, x.fields.flatMap(f => [h('span', {}, f.name), h('span', { class: 'soft' }, label(f))]))), extra ? h('div', { style: 'margin-top:8px' }, extra) : null] : h('div', { class: 'soft' }, kind === 'Trino table' ? 'A table in your own schema. It can be created for you.' : 'A tab in one of your sheets.'));
}

// --- Claude
const cmd = t => h('div', { class: 'row', style: 'margin:4px 0 10px' }, h('pre', { class: 'snip', style: 'margin:0;flex:1' }, t), h('button', { class: 'plain', onclick: () => copy(t) }, 'Copy'));
function claude() {
  const s = app.settings, st = h('p', { class: 'soft', role: 'status' }, 'Checking Claude Code…'), help = h('div');
  const test = h('button', { class: 'plain', onclick: e => busy(e.currentTarget, 'Asking Claude…', async () => {
    try {
      const { id } = await api('claude/send', { ai: 'claude', prompt: 'Reply with the single word: ready' });
      let r; do { r = await api('claude/poll', { id, have: 0 }); if (!r.done) await new Promise(x => setTimeout(x, 200)); } while (!r.done);
      if (r.error) { st.className = 'bad'; st.textContent = r.login ? 'Your Claude sign-in is missing or has expired. Follow the steps below.' : r.error; help.replaceChildren(...steps(true)); } else { st.className = 'ok'; st.textContent = 'Claude answered. You are ready to use the panel.'; help.replaceChildren(); }
    } catch (x) { toast(x.message, true); }
  }) }, 'Test connection');
  const steps = installed => [h('div', { class: 'card' }, h('h3', { style: 'margin-top:4px' }, 'How to connect'), h('ol', { style: 'padding-left:20px;margin:0' },
    installed ? null : h('li', {}, h('b', {}, 'Install Claude Code. '), app.os === 'windows' ? 'Press Start, type PowerShell, open it, then paste this and press Enter:' : 'Open Terminal, paste this and press Enter:', cmd(app.os === 'windows' ? 'irm https://claude.ai/install.ps1 | iex' : 'curl -fsSL https://claude.ai/install.sh | bash')),
    h('li', {}, h('b', {}, 'Sign in. '), installed ? h('span', {}, h('button', { class: 'plain', onclick: async e => { try { await api('claude/signin'); toast('A sign-in window opened. Finish there, then press Test connection.'); } catch (x) { toast(x.message, true); } } }, 'Open sign-in'), ` or run this in ${app.os === 'windows' ? 'PowerShell' : 'Terminal'}:`) : 'In a new window of the same kind, run:', cmd('claude auth login')),
    h('li', {}, 'Your browser opens. Choose the Claude account that has your Pro, Max, Team or Enterprise plan, and press Authorize. If the terminal asks for a code, copy it from the browser and paste it there.'),
    h('li', {}, 'Come back here and press ', h('b', {}, 'Test connection'), '.')),
  h('p', { class: 'soft', style: 'margin:10px 0 0' }, 'No API key is needed, and use counts towards your normal plan limits. If your company manages Claude, you may need the company sign-in: claude auth login --sso'))];
  api('claude/status').then(r => {
    if (!r.installed) { st.className = 'bad'; st.textContent = "Claude Code wasn't found on this computer."; help.replaceChildren(...steps(false)); return; }
    st.className = r.signedIn === false ? 'bad' : 'soft';
    st.textContent = r.signedIn === false ? 'Claude Code is installed but not signed in.' : `Claude Code is installed${r.account ? ', signed in as ' + r.account : ''}. A sign-in can expire, so test it if the panel gives an error.`;
    if (r.signedIn === false) help.replaceChildren(...steps(true));
    else help.replaceChildren(h('details', {}, h('summary', { class: 'soft', style: 'cursor:pointer' }, 'How to connect or sign in again'), steps(true)));
  }).catch(e => { st.className = 'bad'; st.textContent = e.message; });
  return [st, test, help, h('div', { class: 'f' },
    h('span'), rowsBox('claude', 'Claude'),
    field('Model', h('input', { value: s.claudeModel, placeholder: 'Your Claude Code default', spellcheck: false, onchange: e => put({ claudeModel: e.target.value.trim() }) })),
    field('Claude Code path', h('input', { value: s.claudePath, placeholder: 'Found automatically', spellcheck: false, onchange: async e => { await put({ claudePath: e.target.value.trim() }); draw(); } })))];
}
/** For AI apps outside the page, whichever AI the side panel uses. */
function mcp() {
  const conf = JSON.stringify({ mcpServers: { [APP.toLowerCase()]: app.bridge } }, null, 2);
  return [h('h3', {}, 'Connect AI apps (MCP)'), h('p', {}, 'Claude Desktop, and other apps that support MCP, can read your open tabs and propose edits. For Claude Desktop, add this to its configuration file (Settings, Developer, Edit Config). Every run still needs your approval here.'),
  h('pre', { class: 'snip' }, conf), h('button', { class: 'plain', onclick: () => copy(conf) }, 'Copy')];
}
const aiSet = async b => { app.settings = await api('ai/setup', b); app.aiChanged(); };
const rowsBox = (id, name) => check(`Let ${name} see result rows`, app.settings.aiList.find(p => p.id === id).rows, async v => { try { await aiSet({ id, rows: v }); } catch (e) { toast(e.message, true); } }, `Sends the first 50 rows with a question. Rows can hold customer details. When off, ${name} gets only SQL, column names and errors.`);

/** Which AI answers in the side panel, and how it is connected. */
function aiPage() {
  const list = app.settings.aiList, p = list.find(x => x.id === app.settings.ai) || list[0];
  return [h('h3', {}, 'AI for the side panel'), h('div', { class: 'f' }, field('Use', pick(list.map(x => [x.id, x.label]), p.id, async id => { try { await aiSet({ id, use: true }); draw(); } catch (e) { toast(e.message, true); } }), 'Whichever you choose, changes come as a diff to accept, and no query runs without your approval.')),
    ...(p.id === 'claude' ? claude() : otherAi(p)), ...mcp(),
    h('h3', {}, 'Your SQL style'), h('div', { class: 'f' }, field('Style', h('textarea', { value: app.settings.houseStyle, style: 'min-height:210px', onchange: e => put({ houseStyle: e.target.value }) }), 'The AI follows this when it writes SQL. The Format button has its own fixed version.'))];
}
function otherAi(p) {
  const st = h('p', { role: 'status', class: 'soft' }), say = (t, c = 'soft') => { st.textContent = t; st.className = c; };
  const ready = p.hasKey || p.key !== 'yes';
  say(p.key === 'yes' ? p.hasKey ? 'Connected.' : 'Not connected yet.' : '');
  const key = h('input', { type: 'password', autocomplete: 'new-password', placeholder: p.hasKey ? 'Saved. Paste to replace it.' : p.key === 'maybe' ? 'Leave empty if it needs none' : 'Paste your key' });
  const url = h('input', { value: p.url, placeholder: 'https://ai.example.com/v1', spellcheck: false });
  const model = h('input', { value: p.model, list: 'dl-ai', placeholder: 'Choose or type a model', spellcheck: false, onchange: e => aiSet({ id: p.id, model: e.target.value }).catch(x => say(x.message, 'bad')) }), names = h('datalist', { id: 'dl-ai' });
  const load = async quiet => { try { const { models } = await api('ai/models', { id: p.id }); names.replaceChildren(...models.map(value => h('option', { value }))); if (!quiet) say(`${num(models.length)} models found. Click the Model box to choose one.`, 'ok'); return models; } catch (e) { if (!quiet) say(e.message, 'bad'); return []; } };
  const save = async () => {
    const b = { id: p.id }; if (p.id === 'custom' || p.local) b.url = url.value; if (key.value.trim()) b.key = key.value;
    await aiSet(b); p = app.settings.aiList.find(x => x.id === p.id);
    const got = await load(false);
    if (got.length && !p.model && p.local) { model.value = got[0]; await aiSet({ id: p.id, model: got[0] }); }
    key.value = ''; if (p.hasKey) key.placeholder = 'Saved. Paste to replace it.';
  };
  const test = async () => {
    if (model.value.trim() !== p.model) await aiSet({ id: p.id, model: model.value });
    const { id } = await api('claude/send', { ai: p.id, prompt: 'Reply with the single word: ready' });
    let r; do { r = await api('claude/poll', { id, have: 0 }); if (!r.done) await new Promise(x => setTimeout(x, 200)); } while (!r.done);
    if (r.error) say(r.error, 'bad'); else say(`${p.name} answered. You are ready to use the panel.`, 'ok');
  };
  const act = (label, busyText, f, cls = 'plain') => h('button', { class: cls, onclick: e => busy(e.currentTarget, busyText, f).catch(x => say(x.message, 'bad')) }, label);
  if (ready && p.url) load(true);
  return [st,
    p.signin ? h('div', { class: 'card' }, h('p', { style: 'margin-top:0' }, h('b', {}, 'Easiest: sign in. '), `${p.name} opens in your browser, you approve ${APP}, and it is connected. One account covers models from OpenAI, Google, Anthropic and others.`),
      act(p.hasKey ? 'Sign in again' : `Sign in to ${p.name}`, 'Opening…', async () => { const w = window.open('', '_blank'); try { const { url } = await api('ai/signin', { id: p.id }); if (w) { w.opener = null; w.location = url; } else window.open(url, '_blank', 'noopener'); say('Finish in the browser tab that opened, then come back here.'); } catch (e) { w?.close(); throw e; } }, 'primary')) : null,
    p.local ? h('p', {}, `${p.name} runs on this computer, so your questions stay here. Install and start it, load a model, then press Connect.`) : null,
    p.id === 'custom' ? h('p', {}, "For any service that uses OpenAI's chat format, such as a company AI gateway, Azure OpenAI or vLLM. The address usually ends in /v1.") : null,
    h('div', { class: 'f' }, p.id === 'custom' || p.local ? field('Address', url) : null,
      p.key === 'no' ? null : field(p.signin ? 'Or an API key' : 'API key', key, h('span', {}, p.keys ? [h('a', { href: p.keys, target: '_blank', rel: 'noreferrer' }, 'Get a key'), '. '] : null, KEPT[app.secrets])),
      h('span'), h('div', { class: 'row' }, act(p.key === 'no' ? 'Connect' : 'Save and connect', 'Connecting…', save, p.signin ? 'plain' : 'primary'), p.hasKey ? act('Forget the key', 'Removing…', async () => { await aiSet({ id: p.id, key: '' }); draw(); }) : null),
      field('Model', h('div', {}, model, names), p.id === 'openrouter' ? 'For example one whose name starts with openai/, google/ or anthropic/.' : null),
      h('span'), h('div', {}, act('Test connection', 'Asking…', test)),
      h('span'), rowsBox(p.id, p.name)),
    p.local ? null : h('p', { class: 'soft' }, `Your question, the open SQL, table and column names, errors and any past queries it looks up go to ${p.name}. It charges your own account. For work data, check that your company allows it.`)];
}

// --- other devices on the network
function network() {
  const box = h('div', {}, h('p', { class: 'soft' }, 'Checking…'));
  const show = r => box.replaceChildren(...[
    check('Let other devices on my network open ' + APP, r.on, async on => {
      if (on && !await ask('Open it to your network?', h('div', {}, h('p', {}, 'Anyone on the same network who has the access code can run queries with your Trino sign-in and see your history, saved queries and results.'),
        h('p', {}, 'The connection is not encrypted, so use this only on a network you trust, not on public Wi-Fi. On a work network, check that your company allows it.')), [['Cancel', null], ['Switch on', 'yes', 'primary']])) return draw();
      go({ on });
    }, 'Off unless you switch it on. Only private addresses such as 192.168.x.x and 10.x.x.x can connect.'),
    ...(r.on ? [h('h3', {}, 'On the other device'), r.urls.length ? h('p', {}, 'Open ' + (r.urls.length > 1 ? 'one of these addresses' : 'this address') + ' in a browser.' + (r.urls.length > 1 ? ' If one does not answer, try the next.' : '')) : h('p', { class: 'bad' }, 'This computer is not on a private network at the moment. The address appears here once it is.'),
      ...r.urls.map(u => h('div', { class: 'row', style: 'margin:6px 0' }, h('code', { style: 'font-size:16px' }, u), h('button', { class: 'plain', onclick: () => copy(u) }, 'Copy'))),
      ...Object.keys(r.errors).map(ip => h('p', { class: 'bad' }, `Couldn't open ${ip}: ${r.errors[ip]}`)),
      h('h3', {}, 'Access code'), h('div', { class: 'row' }, h('span', { class: 'lancode' }, r.code), h('button', { class: 'plain', onclick: () => copy(r.code) }, 'Copy'), h('button', { class: 'plain', onclick: () => go({ newCode: true }) }, 'New code')),
      h('p', { class: 'soft' }, `${r.devices ? `${r.devices} signed in now. ` : ''}A new code signs every device out. A device stays signed in for up to 7 days, or until ${APP} restarts.`),
      app.os === 'windows' ? h('p', { class: 'soft' }, 'The first time, Windows may ask whether to allow access. Choose Private networks. If a device still cannot connect, a firewall on this computer or your company network is blocking it.') : h('p', { class: 'soft' }, 'If a device cannot connect, a firewall on this computer or your network is blocking it.'),
      h('p', { class: 'soft' }, 'Other devices have their own tabs. They cannot change connections, passwords or these settings, or use the AI panel.')] : [])]);
  const go = async b => { try { show(await api('lan', b)); } catch (e) { toast(e.message, true); } };
  go({});
  return [h('h3', {}, 'Use it from other devices'), box];
}

// --- start and stop
function start() {
  const u = app.startup, running = app.tabs.flatMap(t => t.runs).filter(live).length;
  const set = async on => { try { app.startup = await api('startup', { on }); toast(on ? `${APP} will start when you sign in` : `${APP} no longer starts by itself`); } catch (e) { toast(e.message, true); } draw(); };
  return [h('h3', {}, 'Start by itself'),
    check(`Start ${APP} when I sign in to this computer`, u.on, set, 'It runs quietly in the background, without opening the browser. It does not connect to Trino until you open it.'),
    u.other ? h('p', { class: 'note' }, 'Another copy starts at sign-in now. Switch this on to use this copy instead: ', h('code', {}, u.other)) : null,
    h('p', { style: 'margin-top:12px' }, 'Bookmark ', h('a', { href: location.origin }, location.origin), ' to open it at any time.'),
    app.shortcuts ? [h('h3', {}, 'Icons'), ...[['startMenu', 'In the Start menu', `Then press the Windows key and type ${APP}.`], ['desktop', 'On the desktop']].map(([kind, label, hint]) =>
      h('p', { style: 'margin:6px 0' }, check(label, app.shortcuts[kind], async on => { try { app.shortcuts = await api('shortcut', { kind, on }); toast(on ? 'Icon added' : 'Icon removed'); } catch (e) { toast(e.message, true); } draw(); }, hint))),
      h('p', { class: 'soft' }, `While ${APP} runs, its icon is also by the clock, perhaps behind the small arrow. Right-click it for the network address or to quit.`)] : null,
    app.os === 'mac' ? h('p', { class: 'soft' }, `While ${APP} runs, its icon is in the menu bar at the top of the screen. Click it for the network address or to quit.`) : null,
    h('h3', {}, 'Stop'), h('p', {}, 'Closing the browser tab leaves the app running, so your queries can finish.'),
    h('button', { class: 'plain', onclick: async () => {
      if (!await ask(`Stop ${APP}?`, h('p', {}, running ? 'Running queries will be killed. Your tabs are saved.' : 'Your tabs are saved.'), [['Cancel', null], ['Stop', 'yes', 'primary']])) return;
      try { await api('tabs', app.snapshot()); app.stopped = true; await api('quit'); app.showStopped(); } catch (e) { app.stopped = false; toast(e.message, true); }
    } }, `Stop ${APP}`)].flat();
}
function about() {
  return [h('div', { class: 'row', style: 'margin-top:20px' }, h('img', { src: '/icon.svg', alt: '', width: 48, height: 48 }), h('div', {}, h('div', { style: 'font-size:20px;font-weight:700' }, APP), h('div', { class: 'soft' }, `Version ${app.version}`))),
    h('p', { style: 'margin-top:14px' }, document.querySelector('meta[name=description]').content + '. It runs on this computer and has no server of its own.'),
    h('p', {}, 'Your connections, passwords, sheet links, history and saved queries are kept in your user folder, never in the app folder.'),
    app.repo ? [h('h3', {}, 'Open source'), h('p', {}, `${APP} is free and open source under the MIT licence.`), h('div', { class: 'f', style: 'grid-template-columns:150px minmax(0,1fr)' },
      [['Guide', app.repo + '#readme', 'How to set it up'], ['New versions', app.repo + '/releases', 'Downloads and what changed'], ['Report a problem', app.repo + '/issues', 'Open an issue on GitHub'],
        app.email && ['Contact', `mailto:${app.email}?subject=${encodeURIComponent(`${APP} ${app.version}`)}`, app.email], ['Licence', app.repo + '/blob/main/LICENSE', 'MIT'], ['Source code', app.repo, app.repo.replace('https://', '')]].filter(Boolean)
        .flatMap(([label, href, text]) => [h('span', {}, label), h('a', { href, target: '_blank', rel: 'noreferrer', style: 'justify-self:start' }, text)])),
      h('p', { class: 'soft' }, 'Issues are public, so leave out company names, table names and data.')] : null,
    h('p', { class: 'soft' }, 'Uses the Monaco editor (MIT) and the Hanken Grotesk and JetBrains Mono fonts (SIL Open Font License). Trino is a trademark of the Trino Software Foundation. This app is independent and not endorsed by it.')].flat();
}
