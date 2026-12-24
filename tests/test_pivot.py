"""Pivot results, checked against a plain calculation of the same thing. Run: python tests/test_pivot.py"""
import os, random, sys, tempfile, time
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.pivot import PivotError, period, pivot

COLS = [("day", "date"), ("city", "varchar"), ("amt", "decimal(20,2)"), ("n", "bigint"), ("f", "double"), ("tags", "array(varchar)")]


class Fake:
    columns, capped = [{"name": n, "type": t} for n, t in COLS], False
    def __init__(self, rows): self.rows, self.nrows = rows, len(rows)
    def iter_rows(self): return iter(self.rows)


random.seed(4)
rows = [[f"2026-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}", random.choice(["Pune", "delhi", "Agra", None, ""]),
         None if i % 11 == 0 else f"{random.randint(-10**6, 10**15)}.{random.randint(0, 99):02d}", 9007199254740993 + i % 5, "NaN" if i % 13 == 0 else i / 8, ["a", i % 2]] for i in range(3000)]
V = [{"agg": "sum", "col": 2}, {"agg": "avg", "col": 2}, {"agg": "count"}, {"agg": "distinct", "col": 3}, {"agg": "max", "col": 3}, {"agg": "min", "col": 1}]
p = pivot(Fake(rows), {"rows": [{"col": 1}], "cols": [{"col": 0, "by": "quarter"}], "values": V})
want = defaultdict(list)
for r in rows:
    q = f"2026-Q{(int(r[0][5:7]) + 2) // 3}"
    for k in ((r[1], q), (r[1], None), ("*", q), ("*", None)):
        want[k].append(r)


def check(got, k):
    rs = want[k]
    amt = [Decimal(r[2]) for r in rs if r[2] is not None]
    assert Decimal(got[0]) == sum(amt) and abs(Decimal(got[1]) - sum(amt) / len(amt)) < Decimal("0.000001"), (k, got)
    assert got[2] == str(len(rs)) and got[3] == str(len({r[3] for r in rs})) and got[4] == str(max(r[3] for r in rs)), (k, got)
    text = [r[1] for r in rs if r[1] is not None]
    assert got[5] == (min(text) if text else None), (k, got)


assert [c[0] for c in p["cols"]] == ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"] and [r["key"][0] for r in p["rows"]] == ["", "Agra", "delhi", "Pune", None]
for r in p["rows"]:
    for c, cell in zip(p["cols"], r["cells"]):
        check(cell, (r["key"][0], c[0]))
    check(r["total"], (r["key"][0], None))
for c, cell in zip(p["cols"], p["colTotals"]):
    check(cell, ("*", c[0]))
check(p["grand"], ("*", None))

# no columns, no rows, numbers in number order, NaN left out, a missing combination
p = pivot(Fake([[None, "b", None, 10, "NaN", None], [None, "a", None, 9, 2.5, None], [None, "a", None, None, 1.5, None]]), {"rows": [{"col": 3}], "values": [{"agg": "sum", "col": 4}, {"agg": "sum", "col": 2}, {"agg": "filled", "col": 4}]})
assert [r["key"][0] for r in p["rows"]] == ["9", "10", None] and p["cols"] == [] and p["rows"][0]["total"] is None
assert [r["cells"][0] for r in p["rows"]] == [["2.5", None, "1"], [None, None, "0"], ["1.5", None, "1"]] and p["colTotals"] == [["4", None, "2"]], p
p = pivot(Fake([["2026-01-01", "a", "1.10", 1, 1, None], ["2026-02-01", "b", "2.20", 1, 1, None]]), {"rows": [{"col": 1}], "cols": [{"col": 0}], "values": [{"agg": "sum", "col": 2}]})
assert p["rows"][0]["cells"] == [["1.10"], [None]] and p["grand"] == ["3.30"]
p = pivot(Fake(rows), {"rows": [], "values": [{"agg": "count"}]})
assert len(p["rows"]) == 1 and p["rows"][0]["cells"] == [["3000"]]
assert pivot(Fake([]), {"rows": [{"col": 1}], "values": [{"agg": "count"}]})["rows"] == []
assert pivot(Fake(rows), {"rows": [{"col": 5}], "values": [{"agg": "count"}]})["rows"][0]["key"] == ['["a", 0]']

assert [period("2026-12-24 10:00:00", b) for b in ("", "day", "week", "month", "quarter", "year")] == ["2026-12-24 10:00:00", "2026-12-24", "2026-12-21", "2026-12", "2026-Q4", "2026"]
assert period("hello", "month") == "hello" and period("2026-02-31", "week") == "2026-02-31"

many = Fake([[None, str(i), "1.00", i, 1, None] for i in range(20001)])
for spec in ({"rows": [{"col": 1}], "values": [{"agg": "count"}]}, {"rows": [], "cols": [{"col": 1}], "values": [{"agg": "count"}]}, {"rows": [{"col": 99}], "values": [{"agg": "count"}]},
             {"rows": [{"col": 1}], "values": [{"agg": "sum", "col": 1}]}, {"rows": [{"col": 1}], "values": []}):
    try: pivot(many, spec); raise SystemExit(f"should fail: {spec}")
    except PivotError: pass

big = Fake(rows * 70)
t = time.time(); pivot(big, {"rows": [{"col": 0, "by": "month"}], "cols": [{"col": 1}], "values": V[:3]})
print(f"Pivot checks passed; {big.nrows:,} rows in {time.time() - t:.1f} s")
