// Marks definite mistakes while typing, from the text alone: nothing is sent to Trino. It is not a full parser.
// It stays silent when unsure, because a wrong warning is worse than a missing one.
import { lex, statements } from './lex.js';

export const LIMIT = 60000; // characters; longer texts are not checked, so typing stays quick
const STARTS = new Set('select with values table insert delete update merge create drop alter show describe desc explain analyze use set reset call grant revoke deny comment truncate refresh start commit rollback prepare execute deallocate'.split(' '));
const QUERY = new Set('select with values table insert create explain delete merge'.split(' '));
const AFTER_COMMA = new Set('from where group order having union except intersect join on and or when then else end'.split(' '));
const CLAUSE = { where: 2, group: 3, having: 4, order: 6 }, NAME = { where: 'WHERE', group: 'GROUP BY', having: 'HAVING', order: 'ORDER BY' };
const NEEDS = new Set('select from where and or on having by when then else not in like between join'.split(' ')); // must be followed by something
const ENDS = new Set('from where group order having union except intersect'.split(' '));
const COMMON = ['select', 'from', 'where', 'group', 'order', 'having'];
const PAIR = { ')': '(', ']': '[' };

/** One letter wrong, missing, extra, or two swapped. */
export function near(a, b) {
  if (a === b || Math.abs(a.length - b.length) > 1) return false;
  let i = 0, x = a.length, y = b.length;
  while (i < x && i < y && a[i] === b[i]) i++;
  while (x > i && y > i && a[x - 1] === b[y - 1]) { x--; y--; }
  const p = a.slice(i, x), q = b.slice(i, y);
  return p.length <= 1 && q.length <= 1 || (p.length === 2 && q.length === 2 && p[0] === q[1] && p[1] === q[0]);
}

/** [{ s, e, text }] in the order of the text. */
export function lint(text) {
  if (text.length > LIMIT) return [];
  const out = [], add = (t, msg) => out.push({ s: t.s, e: t.e, text: msg });
  const all = lex(text, true);
  for (const t of all) {
    if (t.k === 'str' && (t.t.split("'").length - 1) % 2) add({ s: t.s, e: t.s + 1 }, "This quote ' is never closed.");
    else if (t.k === 'qid' && (t.t.split('"').length - 1) % 2) add({ s: t.s, e: t.s + 1 }, 'This quote " is never closed.');
    else if (t.k === 'com' && t.t.startsWith('/*') && (t.t.length < 4 || !t.t.endsWith('*/'))) add({ s: t.s, e: t.s + 2 }, 'This comment is never closed with */.');
  }
  if (out.length) return out; // everything after it would be read wrongly
  for (const st of statements(text)) check(lex(st.sql).map(t => ({ ...t, s: t.s + st.start, e: t.e + st.start })), add);
  return out.sort((a, b) => a.s - b.s).slice(0, 30);
}

function check(tk, add) {
  const w = tk.map((t, i) => t.k === 'id' && tk[i - 1]?.t !== '.' && tk[i + 1]?.t !== '.' ? t.t.toLowerCase() : ''); // '' for anything that isn't a bare word
  let open = [], first = tk.findIndex(t => t.t !== '(');
  if (first < 0) first = 0;
  // characters Trino doesn't know, and brackets
  tk.forEach((t, i) => {
    if (t.k !== 'op') return;
    if ('“”‘’'.includes(t.t)) add(t, "This is a typographic quote, often from an email or a document. Use a plain ' instead.");
    else if (t.t === '`') add(t, 'Trino puts names in double quotes, not backticks.');
    else if (t.t === '=' && tk[i + 1]?.t === '=' && tk[i + 1].s === t.e) add({ s: t.s, e: t.e + 1 }, 'Trino compares with a single =.');
    else if (t.t === '&' && tk[i + 1]?.t === '&') add({ s: t.s, e: t.e + 1 }, 'Trino uses AND.');
    else if (t.t === '(' || t.t === '[') open.push(t);
    else if (PAIR[t.t]) {
      if (open.at(-1)?.t === PAIR[t.t]) open.pop();
      else { add(t, `This ${t.t} has no matching ${PAIR[t.t]}.`); open = open.slice(); }
    }
  });
  open.forEach(t => add(t, `This ${t.t} is never closed.`));
  const start = w[first];
  if (tk[first].k === 'id' && start && !STARTS.has(start)) {
    const like = [...STARTS].find(k => k.length > 3 && near(start, k));
    add(tk[first], like ? `Did you mean ${like.toUpperCase()}?` : `A statement can't start with "${tk[first].t}".`);
    if (!like) return;
  }
  tk.forEach((t, i) => {
    if (t.t !== ',') return;
    const next = tk[i + 1];
    if (!next) add(t, 'Nothing follows this comma.');
    else if (next.t === ',') add(t, 'There are two commas in a row.');
    else if (next.t === ')' || AFTER_COMMA.has(w[i + 1])) add(t, `Remove this comma before ${next.t.toUpperCase()}.`);
  });
  if (!QUERY.has(start) || w.includes('begin') || w.includes('function') || open.length) return;

  // one level per bracket: what has been seen in the current SELECT
  const fresh = () => ({ select: false, rank: 0, last: '', joins: [], cases: [] });
  let lv = fresh(), stack = [];
  const close = () => { if (lv.joins.length) add(lv.joins.at(-1), 'This JOIN has no ON or USING.'); lv.cases.forEach(t => add(t, 'This CASE has no END.')); lv.joins = []; lv.cases = []; };
  tk.forEach((t, i) => {
    const k = w[i], next = tk[i + 1], nk = w[i + 1], pk = w[i - 1] ?? '';
    if (t.t === '(' || t.t === '[') { stack.push(lv); lv = fresh(); return; }
    if (t.t === ')' || t.t === ']') { close(); lv = stack.pop() || fresh(); return; }
    if (!k) return;
    if (k === 'select') { if (lv.select) close(); const c = lv.cases; lv = { ...fresh(), select: true, cases: c }; }
    if (k === 'union' || k === 'except' || k === 'intersect') { if (lv.select && k !== 'except' || lv.rank) { close(); lv = fresh(); } }
    if (k === 'case') lv.cases.push(t);
    else if (k === 'end') { if (!lv.cases.pop() && lv.select) add(t, 'This END has no CASE.'); }
    else if (k === 'join') { if (lv.select && lv.rank >= 2) add(t, `JOIN goes before ${lv.last}.`); else if (lv.select && !['cross', 'natural'].includes(pk) && !(w[i - 2] === 'natural' || w[i - 3] === 'natural')) lv.joins.push(t); }
    else if (k === 'on' || k === 'using') lv.joins.pop();
    else if (CLAUSE[k] && lv.select && !(k === 'group' && pk === 'within')) {
      if (lv.joins.length) { add(lv.joins.at(-1), 'This JOIN has no ON or USING.'); lv.joins = []; }
      if (CLAUSE[k] < lv.rank) add(t, `${NAME[k]} goes before ${lv.last}.`);
      else if (CLAUSE[k] === lv.rank) add(t, `There is already a ${NAME[k]} in this SELECT.`);
      else { lv.rank = CLAUSE[k]; lv.last = NAME[k]; }
    }
    if ((k === 'group' && pk !== 'within' || k === 'order') && nk !== 'by') add(t, `${k.toUpperCase()} needs BY after it.`);
    if (NEEDS.has(k) && (!next || next.t === ')' || next.t === ',' || ENDS.has(nk) && !(k === 'by' || k === 'not'))) add(t, `Something is missing after ${t.t.toUpperCase()}.`);
    // three names in a row can't be right, so a near miss of a keyword is one
    else if (['id', 'qid'].includes(next?.k) && ['id', 'qid', 'num', 'str'].includes(tk[i - 1]?.k) || tk[i - 1]?.t === ')' && ['id', 'qid'].includes(next?.k)) {
      const like = lv.select && !KNOWN.has(k) && COMMON.find(c => near(k, c));
      if (like && !KNOWN.has(pk) && !KNOWN.has(nk) || like && ['by'].includes(nk)) add(t, `Did you mean ${like.toUpperCase()}?`);
    }
  });
  close();
}
const KNOWN = new Set(`${[...STARTS].join(' ')} from where group by order having limit offset fetch first next rows only join left right inner full outer cross natural on using and or not in is null as asc desc case when then else end distinct all any some exists between like escape union except intersect interval day month year hour minute second over partition range groups row preceding following unbounded current filter within lateral unnest ordinality tablesample window true false cast at time zone into nulls last date timestamp recursive`.split(/\s+/));
