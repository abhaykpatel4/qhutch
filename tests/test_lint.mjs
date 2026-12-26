// The mistake checker: finds these, and stays quiet on correct SQL. Run: node tests/test_lint.mjs
import assert from 'node:assert/strict';
import { lint, near } from '../web/lint.js';

const good = [
  "select 1", "with a as (select 1 x), b as (select 2 y) select * from a cross join b", "select count(*) filter (where x > 1), sum(y) over (partition by z order by d) from t group by 1 having count(*) > 1 order by 2 desc limit 5",
  "select extract(year from d), trim(both ' ' from s), array_agg(x order by y), listagg(a, ',') within group (order by a) from t where a is distinct from b group by 1",
  "select case when a = 1 then case when b then 1 end else 2 end, \"end\", t.order, t.\"group\" from t left join u on t.id = u.id join v using (id) where x in (select y from z where q) union all select 1, 2, 3, 4, 5 from t where 1 = 1",
  "select * from (select * from a where b = 1) x join (select * from c group by 1) y on x.i = y.i where 1=1 order by 1", "select 'it''s', \"a\"\"b\", '-- no', '/* no' -- it's fine\n from t /* don't */",
  "insert into t select * from u", "create table t with (format = 'ORC', partitioned_by = array['dt']) as select 1 a", "delete from t where a = 1", "merge into t using s on t.id = s.id when matched then update set a = s.a when not matched then insert (a) values (s.a)",
  "update t set a = case when b then 1 end where c", "show tables from hive.x", "grant select on t to u", "explain select 1", "use hive.x;\nselect 1;", "values (1, 'a'), (2, 'b')", "(select 1) union (select 2) order by 1", "select a from t natural left join u where 1 = 1",
  "select a[1], m['k'], x -> 1, transform(a, x -> x + 1) from t, unnest(z) with ordinality as u(v, n) where a between 1 and 2 and not b", "select * from t for timestamp as of timestamp '2026-01-01' where 1=1", "select a b, c as \"from\" from orders form where form.x = 1", "",
  "-- only a note", "select sum(a) from t group by grouping sets ((a), ()) having sum(a) > 1", "select date '2026-01-01' + interval '1' day from t order by a nulls last offset 5 fetch first 5 rows only", "select * except_col, b from t",
];
for (const q of good) assert.deepEqual(lint(q), [], q);

const bad = [["select 'abc from t", 'never closed'], ['select "abc from t', 'never closed'], ['select 1 /* x', 'comment'], ['select (1 from t', '( is never closed'], ['select 1) from t', 'no matching ('], ['select a, from t', 'comma before FROM'], ['select a,, b from t', 'two commas'],
  ['select a, b, from t', 'comma'], ['selct 1', 'Did you mean SELECT'], ['select a form t where 1=1', 'Did you mean FROM', false], ['select a.b fro tab where 1=1', 'Did you mean FROM'], ['select from t', 'missing after SELECT'], ['select a from t where group by 1', 'missing after WHERE'],
  ['select a from t where x = 1 and', 'missing after AND'], ['select a from t group 1', 'needs BY'], ['select a from t order a', 'needs BY'], ['select a from t group by 1 where b', 'WHERE goes before GROUP BY'], ['select a from t where b join u on 1=1', 'JOIN goes before WHERE'], ['select a from t where b where c', 'already a WHERE'],
  ['select a from t join u where b', 'no ON or USING'], ['select case when a then 1 from t', 'no END'], ['select a end from t', 'no CASE'], ['select a from t where b == 1', 'single ='], ['select `a` from t', 'double quotes'], ['select a from t where b = ‘x’', 'typographic'], ['select a from t where b && c', 'uses AND'],
  ['select 1; select 2,', 'Nothing follows'], ['select * from t where x in (1, 2,)', 'comma before )']];
for (const [q, want, must] of bad) { const r = lint(q); if (must !== false || r.length) assert(r.some(x => x.text.includes(want)), `${q} -> ${JSON.stringify(r)}`); for (const x of r) assert(x.s >= 0 && x.e <= q.length && x.s < x.e, q); }
const two = lint('select 1;\nselect a, from t'); assert.equal('select 1;\nselect a, from t'.slice(two[0].s, two[0].e), ','); // positions count from the start of the whole text
assert(near('selct', 'select') && near('form', 'from') && !near('from', 'from') && !near('orders', 'where'));

const big = ('select a, b, count(*) from hive.x.t where dt = \'2026-01-01\' group by 1, 2 union all\n').repeat(700).slice(0, 59900);
const once = () => { const t = performance.now(); lint(big); return performance.now() - t; };
const ms = Math.min(...Array.from({ length: 5 }, once)); // the best of five: one try mostly measures how busy the computer is
assert(ms < 400, `slow: ${ms}`);
assert.deepEqual(lint('select a, from t '.repeat(5000)), []); // too long to check
console.log(`Checker passed: ${good.length} correct and ${bad.length} wrong queries; 60,000 characters in ${ms.toFixed(0)} ms`);
