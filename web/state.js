// State shared by the page's modules. app.js fills in the actions (openTab, run, ...) at start-up.
export const app = { settings: { profiles: [], sources: [], keys: {} }, tabs: [], active: null, bridge: null, editor: null, conn: '' };
export const tab = () => app.tabs.find(t => t.id === app.active);
export const profile = () => app.settings.profiles.find(p => p.id === app.settings.activeProfile);
export const THEMES = { light: ['Light', 'light'], paper: ['Paper: warm and light', 'light'], dark: ['Dark', 'dark'], forest: ['Forest: dark green', 'dark'], midnight: ['Midnight: black, high contrast', 'dark'], system: ['Same as the system'] };
export const CAPS = [100, 500, 1000, 5000, 10000, 100000, 1000000, 0].map(n => [n, n ? n.toLocaleString('en-IN') + ' rows' : 'All rows']);
export const live = r => !!r && (r.state === 'waiting' || r.state === 'running');
export const busy = t => !!t && t.runs.some(live);
export const curRun = t => t?.runs[t.cur];

export const ACTIONS = [
  ['run', 'Run current statement or selection', 'Ctrl+Enter'],
  ['runAll', 'Run every statement in the tab', 'Ctrl+Shift+Enter'],
  ['stop', 'Kill the running query', 'Ctrl+.'],
  ['format', 'Format', 'Alt+Shift+F'],
  ['save', 'Save query', 'Ctrl+S'],
  ['newTab', 'New tab', 'Alt+T'],
  ['closeTab', 'Close tab', 'Alt+W'],
  ['reopenTab', 'Reopen the last closed tab', 'Alt+Shift+T'],
  ['nextTab', 'Next tab', 'Alt+]'],
  ['prevTab', 'Previous tab', 'Alt+['],
  ['layout', 'Results below or to the right of the query', 'Alt+Shift+R'],
  ['side', 'Show or hide the left panel', 'Alt+B'],
  ['claude', 'Show or hide the AI panel', 'Alt+A'],
  ['settings', 'Settings', 'Ctrl+,'],
];
export const keyFor = a => app.settings.keys?.[a] ?? ACTIONS.find(x => x[0] === a)[2];
/** 'Ctrl+Shift+Enter' for a key event, or null while only modifiers are down. */
export function combo(e) {
  if (['Control', 'Shift', 'Alt', 'Meta'].includes(e.key)) return null;
  const c = e.code || '';
  const k = /^Key/.test(c) ? c.slice(3) : /^Digit/.test(c) ? c.slice(5)
    : { BracketLeft: '[', BracketRight: ']', Period: '.', Comma: ',', Slash: '/', Semicolon: ';', Quote: "'", Minus: '-', Equal: '=', Backslash: '\\', Backquote: '`', Space: 'Space', NumpadEnter: 'Enter' }[c] || e.key;
  return [e.ctrlKey || e.metaKey ? 'Ctrl' : '', e.altKey ? 'Alt' : '', e.shiftKey ? 'Shift' : '', k].filter(Boolean).join('+');
}
