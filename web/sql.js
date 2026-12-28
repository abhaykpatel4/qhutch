// Trino language support: colours, statement splitting, completion, ghost text, hovers and signatures.
import { api, h } from './lib.js';
import { lex, statements } from './lex.js';

const KEYWORDS = `SELECT FROM WHERE GROUP BY ORDER HAVING LIMIT OFFSET FETCH FIRST NEXT ROWS ONLY JOIN LEFT RIGHT INNER FULL OUTER CROSS NATURAL ON USING AND OR NOT IN IS NULL BETWEEN LIKE ESCAPE EXISTS ALL ANY SOME DISTINCT AS CASE WHEN THEN ELSE END WITH RECURSIVE UNION INTERSECT EXCEPT VALUES UNNEST ORDINALITY LATERAL TABLESAMPLE BERNOULLI SYSTEM INSERT INTO CREATE OR REPLACE TABLE VIEW MATERIALIZED DROP ALTER ADD COLUMN RENAME TO DELETE UPDATE SET MERGE MATCHED TRUNCATE DESCRIBE SHOW CATALOGS SCHEMAS TABLES COLUMNS FUNCTIONS STATS FOR SESSION EXPLAIN ANALYZE VERBOSE USE CAST TRY_CAST EXTRACT INTERVAL DATE TIMESTAMP TIME ZONE AT YEAR MONTH DAY HOUR MINUTE SECOND ASC DESC NULLS LAST OVER PARTITION RANGE PRECEDING FOLLOWING UNBOUNDED CURRENT ROW WINDOW FILTER WITHIN GROUPING SETS CUBE ROLLUP TRUE FALSE IF PREPARE EXECUTE DEALLOCATE COMMENT PROPERTIES MATCH_RECOGNIZE CURRENT_DATE CURRENT_TIMESTAMP CURRENT_TIME LOCALTIMESTAMP CURRENT_USER CALL GRANT REVOKE`.split(/\s+/);
const TYPES = 'varchar char bigint integer int smallint tinyint double real decimal boolean varbinary json array map row uuid ipaddress'.split(' ');
// Used until the real list arrives from your server.
const FALLBACK = `abs approx_distinct approx_percentile arbitrary array_agg array_distinct array_join avg cardinality ceil coalesce concat contains count count_if date date_add date_diff date_format date_parse date_trunc day day_of_week dense_rank element_at first_value floor format format_datetime from_iso8601_timestamp from_unixtime greatest if json_array_get json_extract json_extract_scalar json_format json_parse json_query json_value lag last_day_of_month last_value lead least length listagg lower lpad ltrim max max_by min min_by mod month now nullif ntile parse_datetime percent_rank rank regexp_extract regexp_like regexp_replace replace reverse round row_number rpad rtrim sequence split split_part strpos substr substring sum to_unixtime transform trim try typeof upper url_extract_host week year zip`
  .split(/\s+/).map(name => ({ name, type: 'scalar', desc: '', sigs: [] }));

const SNIPPETS = [
  ['cte', 'Common table expression', 'WITH ${1:base} AS(\nSELECT ${2:*}\n  FROM ${3:table}\n  WHERE ${4:condition}\n)\nSELECT *\n  FROM ${1:base}'],
  ['casewhen', 'CASE block', 'CASE WHEN ${1:condition} THEN ${2:value}\n            else ${3:other}\n        end as ${4:name}'],
  ['dedupe', 'Latest row per key', 'SELECT *\n  FROM(SELECT *,\n              row_number() over(PARTITION BY ${1:key} ORDER BY ${2:updated_on} desc) krn\n         FROM ${3:table}) t\n  WHERE krn = 1'],
  ['antijoin', 'Rows with no match', 'LEFT JOIN ${1:table} ${2:x} ON ${3:a}.${4:id} = ${2:x}.${4:id}\n  WHERE ${2:x}.${4:id} IS NULL'],
  ['last7', 'Last 7 days of partitions', "${1:PARTITION} >= current_date - interval '7' day"],
];

export { lex, statements } from './lex.js';
export const statementAt = (text, pos) => {
  const all = statements(text);
  return all.find(s => pos >= s.from && pos <= s.end) || all.filter(s => s.start <= pos).pop() || all[0];
};

const STOP = new Set('where join left right inner full cross group order having limit union on window except intersect natural using select from as tablesample offset fetch with unnest lateral values set and or when then else end'.split(' '));
const isName = t => t && (t.k === 'id' || t.k === 'qid');
export function refs(tk) {
  const ctes = {}, out = [];
  tk.forEach((t, i) => { if (isName(t) && tk[i + 1]?.t.toLowerCase() === 'as' && tk[i + 2]?.t === '(' && ['with', ',', 'recursive'].includes(tk[i - 1]?.t.toLowerCase())) ctes[t.t.toLowerCase()] = selectNames(tk, i + 3); });
  for (let i = 0; i < tk.length; i++) {
    if (tk[i].k !== 'id' || !/^(from|join|into|describe|update)$/i.test(tk[i].t)) continue;
    i++;
    for (;;) {
      let sub = null, name = '';
      if (tk[i]?.t === '(') {
        sub = selectNames(tk, i + 1);
        for (let d = 0; i < tk.length; i++) { if (tk[i].t === '(') d++; if (tk[i].t === ')' && !--d) { i++; break; } }
      } else {
        if (!isName(tk[i]) || STOP.has(tk[i].t.toLowerCase())) { i--; break; }
        const parts = [];
        while (isName(tk[i])) { parts.push(tk[i].t.replace(/"/g, '')); i++; if (tk[i]?.t === '.') i++; else break; }
        name = parts.join('.');
      }
      if (tk[i]?.t.toLowerCase() === 'as') i++;
      let alias = null;
      if (isName(tk[i]) && !STOP.has(tk[i].t.toLowerCase())) alias = tk[i++].t.replace(/"/g, '');
      const cte = ctes[name.toLowerCase()];
      if (sub || cte) out.push({ name: alias || name, alias: alias || name, cols: sub || cte });
      else if (name) out.push({ name, alias, table: true });
      if (tk[i]?.t === ',') i++; else { i--; break; }
    }
  }
  // Sub-queries are read from the outside in, so look inside them too.
  for (let i = 0; i < tk.length - 1; i++) if (tk[i].t === '(' && /^(select|with)$/i.test(tk[i + 1].t) && /^(from|join)$/i.test(tk[i - 1]?.t || '')) {
    let d = 0, j = i;
    for (; j < tk.length; j++) { if (tk[j].t === '(') d++; if (tk[j].t === ')' && !--d) break; }
    for (const r of refs(tk.slice(i + 1, j)).list) if (!out.some(o => o.name === r.name && o.alias === r.alias)) out.push(r);
  }
  return { list: out, ctes };
}
/** Output names of the SELECT starting at token i. */
function selectNames(tk, i) {
  if (tk[i]?.t.toLowerCase() !== 'select') return [];
  const out = [];
  let d = 0, last = null;
  const flush = () => { if (last && isName(last) && last.t !== '*') out.push(last.t.replace(/"/g, '')); last = null; };
  for (i++; i < tk.length; i++) {
    const t = tk[i];
    if (t.t === '(') d++;
    if (t.t === ')' && --d < 0) break;
    if (!d && t.t.toLowerCase() === 'from') break;
    if (!d && t.t === ',') { flush(); continue; }
    last = t;
  }
  flush();
  return out;
}

// --- metadata with a small in-page cache
const cache = new Map(), waiting = new Map();
export const meta = {
  functions: FALLBACK, fnMap: new Map(FALLBACK.map(f => [f.name, f])), tables: [], catalog: '', schema: '',
  peek: (kind, name = '') => cache.get(kind + ':' + name.toLowerCase()),
  async get(kind, name = '', opt = {}) {
    const k = kind + ':' + name.toLowerCase();
    if (!opt.refresh && cache.has(k)) return cache.get(k);
    if (!waiting.has(k)) waiting.set(k, api('meta', { kind, name, ...opt }).then(r => { cache.set(k, r.items); return r.items; }).finally(() => waiting.delete(k)));
    return waiting.get(k);
  },
  /** Resolves quickly with whatever is known; a slow lookup fills in for next time. */
  soon: (kind, name, ms = 1500) => Promise.race([meta.get(kind, name).catch(() => []), new Promise(r => setTimeout(() => r(null), ms))]),
  columnsOf: name => cache.get('columns:' + full(name).toLowerCase()),
  reset() { cache.clear(); meta.functions = FALLBACK; meta.fnMap = new Map(FALLBACK.map(f => [f.name, f])); },
  async loadTables() {
    const { known, cached } = await api('suggest/tables');
    const seen = new Set(known.map(t => key(t.name)));
    meta.tables = [...known, ...cached.filter(n => !seen.has(key(n))).map(name => ({ name, uses: 0, alias: '' }))];
  },
  async loadFunctions() {
    const f = await meta.get('functions');
    if (f.length) { meta.functions = f; meta.fnMap = new Map(f.map(x => [x.name, x])); }
  },
};
const key = n => n.toLowerCase().split('.').slice(-2).join('.');
const RESERVED = new Set(`alter and as auto between by case cast constraint create cross cube current_catalog current_date current_path current_role current_schema current_time current_timestamp current_user deallocate delete describe distinct drop else end escape except exists extract false for from full group grouping having in inner insert intersect into is join json_array json_exists json_object json_query json_table json_value left like listagg localtime localtimestamp natural normalize not null on or order outer prepare recursive right rollup select skip table then trim true uescape union unnest using values when where with`.split(' '));
/** A column or table name as Trino reads it: in double quotes where it needs them. */
export const quote = n => /^[a-z_][\w]*$/i.test(n) && !RESERVED.has(n.toLowerCase()) ? n : `"${n.replace(/"/g, '""')}"`;
const full = n => { const p = n.split('.'); return p.length === 1 && meta.schema ? `${meta.catalog}.${meta.schema}.${n}` : p.length === 2 && meta.catalog ? `${meta.catalog}.${n}` : n; };

export function setup(monaco, prefs) {
  const L = 'trino';
  monaco.languages.register({ id: L });
  monaco.languages.setLanguageConfiguration(L, {
    comments: { lineComment: '--', blockComment: ['/*', '*/'] },
    brackets: [['(', ')'], ['[', ']']],
    autoClosingPairs: [{ open: '(', close: ')' }, { open: '[', close: ']' }, { open: "'", close: "'", notIn: ['string', 'comment'] }, { open: '"', close: '"', notIn: ['string', 'comment'] }],
    surroundingPairs: [{ open: '(', close: ')' }, { open: "'", close: "'" }, { open: '"', close: '"' }],
    wordPattern: /[\w$@]+/,
  });
  monaco.languages.setMonarchTokensProvider(L, {
    ignoreCase: true, keywords: KEYWORDS.map(k => k.toLowerCase()), types: TYPES, defaultToken: '',
    tokenizer: {
      root: [
        [/--.*$/, 'comment'], [/\/\*/, 'comment', '@com'], [/'/, 'string', '@str'], [/"[^"]*"/, 'identifier.quote'],
        [/\{\{\s*\w+\s*\}\}/, 'variable.param'],
        [/\d+(\.\d+)?(e[+-]?\d+)?/, 'number'],
        [/[a-z_@$][\w@$]*(?=\s*\()/, { cases: { '(select|from|where|and|or|not|in|on|as|over|when|then|else|exists|values|using|by|join|union|all|filter|if)': 'keyword', '@types': 'type', '@default': 'function' } }],
        [/[a-z_@$][\w@$]*(?=\s*\.)/, 'namespace'], [/(\.)([a-z_@$][\w@$]*)/, ['delimiter', 'column']],
        [/[a-z_@$][\w@$]*/, { cases: { '@keywords': 'keyword', '@types': 'type', '@default': 'identifier' } }],
        [/[;,.]/, 'delimiter'], [/[()[\]]/, '@brackets'], [/[<>=!%&+\-*/|~^]+/, 'operator'],
      ],
      com: [[/\*\//, 'comment', '@pop'], [/./, 'comment']],
      str: [[/''/, 'string'], [/'/, 'string', '@pop'], [/[^']+/, 'string']],
    },
  });
  // The editor's menus, lists and pop-ups in the colours of each theme: raised surface, text, chosen line, its text, lines
  const MENU = { 'studio-light': '#ffffff #15232e #cfe6ee #15232e #d3dde5', 'studio-dark': '#223441 #dfe8ee #28566a #ffffff #30444f', 'studio-paper': '#fffaf0 #33291c #f0d9b4 #33291c #dccfb6',
    'studio-midnight': '#171a21 #f4f6fa #1f3d66 #ffffff #2c313d', 'studio-forest': '#23342a #e3ece4 #2f5a3d #ffffff #33483b' };
  // The letters that match what you typed, on a plain row and on the chosen one
  const MATCH = { 'studio-light': '#0a56a0 #0a4f94', 'studio-dark': '#7fd3ea #a5e6f8', 'studio-paper': '#8a4b16 #7a3d0c', 'studio-midnight': '#8fc0ff #a9d0ff', 'studio-forest': '#9be096 #b9f2b4' };
  const menus = name => { const [hit, hitOn] = MATCH[name].split(' '), [bg, ink, sel, on, line] = MENU[name].split(' '); return { 'menu.background': bg, 'menu.foreground': ink, 'menu.selectionBackground': sel, 'menu.selectionForeground': on, 'menu.separatorBackground': line, 'menu.border': line,
    'editorWidget.background': bg, 'editorWidget.foreground': ink, 'editorWidget.border': line, 'editorSuggestWidget.background': bg, 'editorSuggestWidget.foreground': ink, 'editorSuggestWidget.border': line, 'editorSuggestWidget.selectedBackground': sel, 'editorSuggestWidget.selectedForeground': on,
    'editorHoverWidget.background': bg, 'editorHoverWidget.foreground': ink, 'editorHoverWidget.border': line, 'quickInput.background': bg, 'quickInput.foreground': ink, 'quickInputList.focusBackground': sel, 'quickInputList.focusForeground': on, 'list.hoverBackground': sel,
    'editorSuggestWidget.highlightForeground': hit, 'editorSuggestWidget.focusHighlightForeground': hitOn, 'list.highlightForeground': hit, 'list.focusHighlightForeground': hitOn }; };
  const theme = (name, base, c, bg) => monaco.editor.defineTheme(name, {
    base, inherit: true,
    rules: Object.entries(c).map(([token, v]) => ({ token, foreground: v.split(' ')[0], fontStyle: v.split(' ')[1] || '' })),
    colors: { ...menus(name), ...bg },
  });
  theme('studio-light', 'vs', { keyword: '0d5c75 bold', function: '7a3e9d', type: '1f6f5c', string: '9a4a00', number: 'b0246a', comment: '667c8b italic', namespace: '3f5872', column: '15232e', identifier: '15232e', 'identifier.quote': '15232e', operator: '4d6070', 'variable.param': 'b3261e bold' },
    { 'editor.background': '#ffffff', 'editorLineNumber.foreground': '#90a3b1', 'editor.lineHighlightBackground': '#f4f8fa', 'editor.selectionBackground': '#c5e1eb', 'editorGhostText.foreground': '#758997', 'editorCursor.foreground': '#0d5c75' });
  theme('studio-dark', 'vs-dark', { keyword: '6cc4dc bold', function: 'cda4ea', type: '7fd1b9', string: 'f0b27a', number: 'f394bd', comment: '8299a7 italic', namespace: 'a9bfd2', column: 'dfe8ee', identifier: 'dfe8ee', 'identifier.quote': 'dfe8ee', operator: '9db0bd', 'variable.param': 'ff9b8f bold' },
    { 'editor.background': '#16232d', 'editorLineNumber.foreground': '#5d7382', 'editor.lineHighlightBackground': '#1b2b37', 'editor.selectionBackground': '#2c5a6e', 'editorGhostText.foreground': '#7f95a3', 'editorCursor.foreground': '#6cc4dc' });

  theme('studio-paper', 'vs', { keyword: '8a4b16 bold', function: '7a3e9d', type: '2f6b4f', string: '9a3b00', number: 'a3245f', comment: '7a6a52 italic', namespace: '5a4a33', column: '33291c', identifier: '33291c', 'identifier.quote': '33291c', operator: '6b5b45', 'variable.param': 'a8261c bold' },
    { 'editor.background': '#fbf5e9', 'editorLineNumber.foreground': '#a8997f', 'editor.lineHighlightBackground': '#f5ecd9', 'editor.selectionBackground': '#ecd3a8', 'editorGhostText.foreground': '#8f8067', 'editorCursor.foreground': '#8a4b16' });
  theme('studio-midnight', 'vs-dark', { keyword: '7db4ff bold', function: 'd9a8ff', type: '7fe3c4', string: 'ffc08a', number: 'ff9ecb', comment: '98a3b8 italic', namespace: 'b9c8e0', column: 'f4f6fa', identifier: 'f4f6fa', 'identifier.quote': 'f4f6fa', operator: 'c3ccdb', 'variable.param': 'ff8f8f bold' },
    { 'editor.background': '#000000', 'editorLineNumber.foreground': '#7a8599', 'editor.lineHighlightBackground': '#10131a', 'editor.selectionBackground': '#28508a', 'editorGhostText.foreground': '#8d98ad', 'editorCursor.foreground': '#7db4ff' });
  theme('studio-forest', 'vs-dark', { keyword: '8fd18a bold', function: 'd8b4e8', type: '7fd1c0', string: 'f0c08a', number: 'f3a0b8', comment: '8aa191 italic', namespace: 'b4c9b8', column: 'e3ece4', identifier: 'e3ece4', 'identifier.quote': 'e3ece4', operator: 'a3b7a8', 'variable.param': 'ff9f8e bold' },
    { 'editor.background': '#16211b', 'editorLineNumber.foreground': '#647a6b', 'editor.lineHighlightBackground': '#1c2a22', 'editor.selectionBackground': '#33603f', 'editorGhostText.foreground': '#829a89', 'editorCursor.foreground': '#8fd18a' });

  const K = monaco.languages.CompletionItemKind;
  const RULE = monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet;

  monaco.languages.registerCompletionItemProvider(L, {
    triggerCharacters: ['.', ' '],
    async provideCompletionItems(model, pos, ctx) {
      const text = model.getValue(), off = model.getOffsetAt(pos);
      const st = statementAt(text, off) || { sql: '', start: 0, from: 0 };
      const before = text.slice(st.from, off);
      const all = lex(before, true), lastAny = all[all.length - 1];
      if (lastAny && ((lastAny.k === 'com' && (!lastAny.t.endsWith('*/'))) || (lastAny.k === 'str' && !/^'(?:[^']|'')*'$/.test(lastAny.t)))) return { suggestions: [] };
      const path = /((?:"[^"]*"|[\w$@]+)\.)*[\w$@]*$/.exec(before)[0];
      const prev = lex(before.slice(0, before.length - path.length));
      const pw = prev[prev.length - 1]?.t.toLowerCase() || '';
      const spaced = ctx.triggerKind === monaco.languages.CompletionTriggerKind.TriggerCharacter && ctx.triggerCharacter === ' ';
      if (spaced && !/^(from|join|on|where|and|by|or|select)$/.test(pw)) return { suggestions: [] };
      const full_tk = lex(text.slice(st.from, st.end ?? text.length));
      const { list, ctes } = refs(full_tk);
      const tables = list.filter(r => r.table);
      const range = n => ({ startLineNumber: pos.lineNumber, endLineNumber: pos.lineNumber, startColumn: pos.column - n, endColumn: pos.column });
      const out = [];
      const add = (rank, label, kind, insertText, detail, extra = {}) => out.push({ label, kind, insertText, detail, sortText: String(rank).padStart(8, '0'), range: range(path.length), ...extra });
      const parts = path.split('.').map(p => p.replace(/"/g, ''));
      const leaf = parts.length > 1 ? { range: range(parts[parts.length - 1].length) } : {};

      const columnsOf = async (r, rank, prefix, used) => {
        if (r.cols) { r.cols.forEach(c => add(rank, prefix + quote(c), K.Field, prefix + quote(c), r.name, prefix || parts.length < 2 ? {} : leaf)); return; }
        const cols = await meta.soon('columns', full(r.name)) || [];
        const seen = new Set(cols.map(c => c.name.toLowerCase()));
        const list = [...cols, ...Object.keys(used || {}).filter(c => !seen.has(c)).map(name => ({ name, type: 'from your queries' }))];
        for (const c of list) {
          const u = used?.[c.name.toLowerCase()] || 0;
          add(rank + 500 - Math.min(u, 499), { label: prefix + quote(c.name), description: u ? `used ${u}×` : '' }, K.Field, prefix + quote(c.name), c.type + (c.part ? ', partition' : ''),
            { documentation: c.comment || undefined, ...(parts.length > 1 ? leaf : {}) });
        }
      };

      if (parts.length > 1) {
        const owner = parts.slice(0, -1);
        if (owner.length === 1) {
          const o = owner[0].toLowerCase();
          const r = list.find(r => (r.alias || r.name.split('.').pop()).toLowerCase() === o) || (ctes[o] && { name: owner[0], cols: ctes[o] });
          if (r) {
            const c = r.table ? await api('suggest/context', { tables: [{ name: r.name, alias: r.alias }] }).catch(() => ({ columns: {} })) : { columns: {} };
            await columnsOf(r, 0, '', c.columns[r.name]);
            return { suggestions: out, incomplete: r.table && !meta.peek('columns', full(r.name)) };
          }
        }
        const prefix = owner.join('.').toLowerCase() + '.';
        // Tables you have used or that are already listed under this path.
        for (const t of meta.tables) {
          const n = t.name.toLowerCase(), hit = n.startsWith(prefix) ? t.name : ('.' + n).includes('.' + prefix) ? t.name.slice(n.indexOf(prefix)) : null;
          if (hit && out.length < 3000) add(5000 - Math.min(t.uses, 4999), { label: hit.slice(prefix.length), description: t.uses ? `used ${t.uses}×` : '' }, K.Struct, hit.slice(prefix.length), 'table', { range: range(path.length - prefix.length) });
        }
        const have = new Set(out.map(o => o.insertText.toLowerCase()));
        let slow = false;
        const more = async (kind, name, k, detail) => {
          const l = await meta.soon(kind, name);
          if (!l) slow = true;
          for (const x of l || []) if (!have.has(x.toLowerCase())) add(9000, quote(x), k, quote(x), detail, leaf);
        };
        if (owner.length === 1) {
          const cats = await meta.soon('catalogs', '', 400) || [];
          if (cats.includes(owner[0].toLowerCase()) || owner[0].toLowerCase() === meta.catalog) await more('schemas', owner[0], K.Module, 'schema');
          else if (meta.catalog) await more('tables', `${meta.catalog}.${owner[0]}`, K.Struct, 'table');
        } else if (owner.length === 2) await more('tables', owner.join('.'), K.Struct, 'table');
        return { suggestions: out, incomplete: slow };
      }

      if (/^(from|join|into|table|describe|update)$/.test(pw) || (pw === ',' && /\bfrom\s+[^()]*$/i.test(before) && !/\b(where|on|group|order)\b[^()]*$/i.test(before))) {
        Object.keys(ctes).forEach(c => add(0, c, K.Variable, c, 'in this query'));
        const joined = pw === 'join' && tables.length ? (await api('suggest/context', { tables: tables.slice(0, 6) }).catch(() => ({}))).partners || {} : {};
        for (const t of meta.tables.slice(0, 6000)) {
          const b = joined[t.name] || 0, s = t.name.split('.').pop();
          add(b ? 100 - Math.min(b, 99) : 5000 - Math.min(t.uses, 4900), { label: t.name, description: b ? `joined ${b}×` : t.uses ? `used ${t.uses}×` : '' }, K.Struct, t.name, 'table', { filterText: path.includes('.') ? t.name : `${s} ${t.name}` });
        }
        (await meta.soon('catalogs', '', 400) || []).forEach(c => add(7000, c, K.Module, c, 'catalog'));
        if (meta.catalog) (await meta.soon('schemas', meta.catalog, 800) || []).forEach(s => add(7500, `${meta.catalog}.${s}`, K.Module, `${meta.catalog}.${s}`, 'schema', { filterText: `${s} ${meta.catalog}.${s}` }));
        if (pw !== ',') return { suggestions: out };
      }

      const c = tables.length ? await api('suggest/context', { tables: tables.slice(0, 8) }).catch(() => null) : null;
      if (c && pw === 'on') {
        const cur = refs(lex(before)).list.pop(), me = cur?.alias || cur?.name.split('.').pop();
        c.joins.filter(j => !me || j.left === me || j.right === me).forEach((j, i) => add(i, { label: j.text, description: `used ${j.uses}×` }, K.Reference, j.text, 'join you have used'));
      }
      const clause = [...prev].reverse().find(t => /^(select|from|where|on|group|order|having)$/i.test(t.t))?.t.toLowerCase();
      if (c && clause === 'where' && /^(where|and|or)$/.test(pw))
        c.filters.slice(0, 20).forEach((f, i) => add(10 + i, { label: f.text.length > 90 ? f.text.slice(0, 90) + '…' : f.text, description: `used ${f.uses}×` }, K.Reference, f.text, 'filter you have used', { documentation: f.text, filterText: f.text }));
      const many = list.length > 1;
      await Promise.all(list.slice(0, 8).map((r, i) => columnsOf(r, 1000 + i * 600, many ? (r.alias || r.name.split('.').pop()) + '.' : '', c?.columns[r.name])));
      if (many) list.forEach(r => { const a = r.alias || r.name.split('.').pop(); add(900, a, K.Variable, a, r.name); });
      for (const f of meta.functions) add(20000, f.name, K.Function, f.name + '($0)', f.sigs[0] ? `(${f.sigs[0][0]}) ${f.sigs[0][1]}` : 'function', { insertTextRules: RULE, documentation: f.desc, command: { id: 'editor.action.triggerParameterHints', title: '' } });
      KEYWORDS.forEach(k => add(30000, k, K.Keyword, k, ''));
      const part = (prefs().partitionColumns || 'dt').split(',')[0].trim() || 'dt';
      SNIPPETS.map(([n, d, t]) => [n, d, t.replace('PARTITION', part)]).forEach(([n, d, t]) => add(29000, n, K.Snippet, t, d, { insertTextRules: RULE, documentation: t.replace(/\$\{\d+:([^}]*)\}/g, '$1') }));
      return { suggestions: out, incomplete: tables.some(t => !meta.peek('columns', full(t.name))) };
    },
  });

  monaco.languages.registerInlineCompletionsProvider(L, {
    async provideInlineCompletions(model, pos, ctx, token) {
      if (!prefs().ghostText) return { items: [] };
      const after = model.getLineContent(pos.lineNumber).slice(pos.column - 1);
      if (after.trim() && !/^[)\s;]*$/.test(after)) return { items: [] };
      await new Promise(r => setTimeout(r, 120));
      if (token.isCancellationRequested) return { items: [] };
      const before = model.getValueInRange({ startLineNumber: Math.max(1, pos.lineNumber - 40), startColumn: 1, endLineNumber: pos.lineNumber, endColumn: pos.column });
      const r = await api('suggest/inline', { before }).catch(() => null);
      if (!r?.text || token.isCancellationRequested) return { items: [] };
      return { items: [{ insertText: r.text, range: { startLineNumber: pos.lineNumber, endLineNumber: pos.lineNumber, startColumn: pos.column, endColumn: pos.column } }] };
    },
    freeInlineCompletions() {}, disposeInlineCompletions() {},
  });

  monaco.languages.registerSignatureHelpProvider(L, {
    signatureHelpTriggerCharacters: ['(', ','],
    provideSignatureHelp(model, pos) {
      const tk = lex(model.getValueInRange({ startLineNumber: Math.max(1, pos.lineNumber - 30), startColumn: 1, endLineNumber: pos.lineNumber, endColumn: pos.column }));
      let d = 0, arg = 0;
      for (let i = tk.length - 1; i > 0; i--) {
        if (tk[i].t === ')') d++;
        else if (tk[i].t === '(') {
          if (d-- === 0) {
            const f = meta.fnMap.get(tk[i - 1].t.toLowerCase());
            if (!f?.sigs.length) return null;
            const n = f.sigs.findIndex(s => s[0].split(',').length > arg);
            return { value: { activeSignature: Math.max(0, n), activeParameter: arg, signatures: f.sigs.map(([a, r]) => ({ label: `${f.name}(${a}) → ${r}`, documentation: f.desc, parameters: splitArgs(a).map(label => ({ label })) })) }, dispose() {} };
          }
        } else if (tk[i].t === ',' && d === 0) arg++;
        else if (tk[i].t === ';') return null;
      }
      return null;
    },
  });

  monaco.languages.registerHoverProvider(L, {
    async provideHover(model, pos) {
      const w = model.getWordAtPosition(pos);
      if (!w) return null;
      const line = model.getLineContent(pos.lineNumber);
      const s = /[\w$@".]*$/.exec(line.slice(0, w.endColumn - 1))[0], e = /^(\.[\w$@"]+)*/.exec(line.slice(w.endColumn - 1))[0];
      const st = statementAt(model.getValue(), model.getOffsetAt(pos));
      const { list } = refs(lex(st?.sql || ''));
      const name = (s + e).replace(/"/g, '');
      const t = list.find(r => r.table && r.name.toLowerCase() === name.toLowerCase());
      if (t) {
        const cols = await meta.soon('columns', full(t.name), 6000);
        if (!cols?.length) return null;
        return { contents: [{ value: `**${t.name}**, ${cols.length} columns` }, { value: '```\n' + cols.slice(0, 40).map(c => c.name.padEnd(30) + ' ' + c.type).join('\n') + (cols.length > 40 ? '\n…' : '') + '\n```' }] };
      }
      const f = meta.fnMap.get(w.word.toLowerCase());
      if (f?.sigs.length && /^\s*\(/.test(line.slice(w.endColumn - 1))) return { contents: [{ value: '```\n' + f.sigs.map(([a, r]) => `${f.name}(${a}) → ${r}`).join('\n') + '\n```' }, { value: f.desc }] };
      const owner = s.includes('.') ? s.split('.')[0].toLowerCase() : null;
      for (const r of list.filter(r => r.table && (!owner || (r.alias || r.name.split('.').pop()).toLowerCase() === owner))) {
        const c = (meta.peek('columns', full(r.name)) || []).find(c => c.name.toLowerCase() === w.word.toLowerCase());
        if (c) return { contents: [{ value: `**${c.name}** \`${c.type}\`` }, { value: r.name + (c.comment ? `\n\n${c.comment}` : '') }] };
      }
      return null;
    },
  });
  monaco.languages.registerDocumentFormattingEditProvider(L, {
    async provideDocumentFormattingEdits(model) { const r = await api('format', { sql: model.getValue() }); return [{ range: model.getFullModelRange(), text: r.sql }]; },
  });
}
function splitArgs(a) {
  const out = []; let d = 0, cur = '';
  for (const ch of a) { if ('(<'.includes(ch)) d++; if (')>'.includes(ch)) d--; if (ch === ',' && d <= 0) { out.push(cur.trim()); cur = ''; } else cur += ch; }
  return cur.trim() ? [...out, cur.trim()] : out;
}

// --- checks before running
const strip = sql => lex(sql).map(t => t.k === 'str' ? "''" : t.t).join(' ');
export function destructive(sql) {
  // EXPLAIN ANALYZE really runs the statement it explains.
  const t = strip(sql).replace(/^\s*explain\s+analyze\s+(verbose\s+)?/i, '');
  const m = /^\s*(drop|delete|truncate|alter|update|merge|create or replace)\b\s*([\w]*)/i.exec(t);
  return m ? m[0].trim().toUpperCase() : null;
}
/** Tables with a known partition column that the statement never mentions. */
export function unfiltered(sql, partCols) {
  if (!/^\s*\(*\s*(select|with|insert|create)/i.test(strip(sql))) return [];
  const words = new Set(lex(sql).map(t => t.t.toLowerCase().replace(/"/g, ''))), seen = new Set(), out = [];
  for (const r of refs(lex(sql)).list) {
    if (!r.table || seen.has(r.name)) continue;
    seen.add(r.name);
    const cols = meta.peek('columns', full(r.name));
    const p = cols?.filter(c => c.part || partCols.includes(c.name.toLowerCase())) || [];
    if (p.length && !p.some(c => words.has(c.name.toLowerCase()))) out.push([r.name, p[0].name]);
  }
  return out;
}
/** Look up the columns of every table in the statement. Resolves when they are known or the time is up. */
export const warm = (sql, ms = 0) => {
  const all = Promise.all(refs(lex(sql)).list.filter(r => r.table && r.name.includes('.')).slice(0, 8).map(r => meta.get('columns', full(r.name)).catch(() => {})));
  return ms ? Promise.race([all, new Promise(r => setTimeout(r, ms))]) : all;
};
