// Splits SQL into tokens and statements. No page needed, so tests can use it too.
const RX = /(\s+)|(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|('(?:[^']|'')*(?:'|$))|("(?:[^"]|"")*(?:"|$))|(\d+(?:\.\d+)?)|([A-Za-z_@$][\w@$]*)|(<>|!=|>=|<=|\|\||->|=>|[\s\S])/g;
const KIND = [, 'ws', 'com', 'str', 'qid', 'num', 'id', 'op'];
export function lex(sql, all) {
  const out = [];
  for (const m of sql.matchAll(RX)) {
    const k = KIND[m.findIndex((x, i) => i && x !== undefined)];
    if (all || (k !== 'ws' && k !== 'com')) out.push({ k, t: m[0], s: m.index, e: m.index + m[0].length });
  }
  return out;
}

/** Statements with the position of their first word: [{sql, start, end}] */
export function statements(text) {
  const out = [];
  let from = 0;
  const push = end => {
    const raw = text.slice(from, end);
    if (lex(raw).length) {
      const lead = raw.length - raw.trimStart().length;
      out.push({ sql: raw.trim(), start: from + lead, end, from });
    }
    from = end + 1;
  };
  for (const t of lex(text, true)) if (t.t === ';' && t.k === 'op') push(t.s);
  push(text.length);
  return out;
}
