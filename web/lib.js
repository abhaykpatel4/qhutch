export const $ = (s, r = document) => r.querySelector(s);
export const APP = $('meta[name=app-name]').content;
const TOKEN = $('meta[name=studio-token]').content;

export function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k in e && !k.startsWith('aria') && k !== 'list') e[k] = v;
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const k of kids.flat(3)) if (k != null && k !== false) e.append(k);
  return e;
}

export async function api(path, body = {}, raw) {
  let r;
  try {
    r = await fetch('/api/' + path, {
      method: 'POST',
      headers: { 'X-Studio-Token': TOKEN, ...(raw || { 'Content-Type': 'application/json' }) },
      body: raw ? body : JSON.stringify(body),
    });
  } catch {
    throw Object.assign(new Error(`${APP} has stopped. Start it again; your tabs are saved.`), { offline: true });
  }
  const d = await r.json();
  if (!r.ok) throw Object.assign(new Error(d.error || 'Request failed'), d);
  return d;
}

export function toast(text, bad, action, stay) {
  const t = h('div', { class: 'toast' + (bad ? ' bad' : '') }, text, action ? h('button', { onclick: () => { t.remove(); action[1](); } }, action[0]) : null);
  $('#toasts').append(t);
  if (!stay) setTimeout(() => t.remove(), bad ? 8000 : 4000);
  return t;
}

/** Dialog that resolves with the pressed button's value (null on Esc). */
export function ask(title, body, buttons) {
  return new Promise(done => {
    const d = h('dialog', {}, h('div', { class: 'in' }, h('h2', {}, title), body,
      h('div', { class: 'btns' }, buttons.map(([label, val, cls]) =>
        h('button', { class: cls || 'plain', onclick: () => { const v = typeof val === 'function' ? val() : val; d.close(); d.remove(); done(v); } }, label)))));
    d.addEventListener('close', () => { d.remove(); done(null); });
    document.body.append(d);
    d.showModal();
    (d.querySelector('input,textarea') || d.querySelector('.primary') || d).focus();
  });
}

export function menu(anchor, items) {
  document.querySelector('.menu')?.remove();
  const r = anchor.getBoundingClientRect();
  const m = h('div', { class: 'menu', role: 'menu' }, items.map(([label, fn]) => h('button', { role: 'menuitem', onclick: () => { m.remove(); fn(); } }, label)));
  document.body.append(m);
  m.style.left = Math.min(r.left, innerWidth - m.offsetWidth - 8) + 'px';
  m.style.top = (r.bottom + m.offsetHeight + 8 > innerHeight ? Math.max(8, r.top - m.offsetHeight - 4) : r.bottom + 4) + 'px';
  m.querySelector('button')?.focus();
  setTimeout(() => {
    const off = e => { if (e.type === 'keydown' && e.key !== 'Escape') return; if (e.type !== 'keydown' && m.contains(e.target)) return; m.remove(); removeEventListener('mousedown', off, true); removeEventListener('keydown', off, true); };
    addEventListener('mousedown', off, true); addEventListener('keydown', off, true);
  });
}

export const num = n => n == null ? '–' : Number(n).toLocaleString('en-IN');
export const short = n => n == null ? '–' : n < 1e4 ? num(Math.round(n)) : n < 1e6 ? (n / 1e3).toFixed(1) + 'K' : n < 1e9 ? (n / 1e6).toFixed(1) + 'M' : (n / 1e9).toFixed(2) + 'B';
export const bytes = b => { if (b == null) return '–'; let i = 0; while (b >= 1024 && i < 5) { b /= 1024; i++; } return b.toFixed(i && b < 100 ? 1 : 0) + ' ' + ['B', 'KB', 'MB', 'GB', 'TB', 'PB'][i]; };
export const dur = ms => ms == null ? '–' : ms < 1000 ? ms + ' ms' : ms < 60000 ? (ms / 1000).toFixed(1) + ' s' : ms < 3600000 ? `${Math.floor(ms / 60000)}m ${Math.floor(ms / 1000) % 60}s` : `${Math.floor(ms / 3600000)}h ${Math.floor(ms / 60000) % 60}m`;
/** Browsers allow the clipboard API only on this computer or over https, so other devices use the older way. */
export async function clip(t) {
  if (navigator.clipboard && isSecureContext) return navigator.clipboard.writeText(t);
  const a = h('textarea', { value: t, style: 'position:fixed;opacity:0' }), was = document.activeElement;
  (document.querySelector('dialog[open]') || document.body).append(a); a.select();
  const ok = document.execCommand('copy');
  a.remove(); was?.focus();
  if (!ok) throw new Error("The browser didn't allow copying.");
}
export const copy = async t => { try { await clip(t); toast('Copied'); } catch (e) { toast(e.message, true); } };
export const debounce = (f, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; };
/** A small line drawing, 16 by 16. */
export const icon = d => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('width', 15); s.setAttribute('height', 15); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', 'currentColor'); p.setAttribute('stroke-width', 1.5); p.setAttribute('stroke-linecap', 'round'); p.setAttribute('stroke-linejoin', 'round'); s.append(p); return s; };
