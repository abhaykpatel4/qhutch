"""Parquet files, read back with whichever readers are installed (pyarrow, duckdb, polars). Run: python tests/test_parquet.py"""
import datetime as dt, io, os, sys, tempfile
from decimal import Decimal
from pathlib import Path

os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import export, parquet

TYPES = ["bigint", "double", "boolean", "date", "decimal(10,2)", "decimal(38,6)", "timestamp(3)", "timestamp(9)", "varchar", "array(integer)", "date", "bigint", "varchar"]
NAMES = ["id", "d", "b", "day", "amt", "big", "ts", "ts9", "txt", "arr", "odd_day", "id", "empty"]


class Fake:
    columns, sql = [{"name": n, "type": t} for n, t in zip(NAMES, TYPES)], "select"

    def __init__(self, n): self.n = n

    def iter_rows(self):
        for i in range(self.n):
            if i % 7 == 3:
                yield [None] * len(NAMES)
            else:
                yield [9007199254740993 + i, "NaN" if i == 1 else i / 4, i % 3 == 0, "2026-12-24", f"{-i}.05", "12345678901234567890123456789012.123456",
                       "2026-12-24 10:11:12.123", "2026-12-24 10:11:12.123456789", f"é✓ {i}", [1, None], "10000-01-01" if i == 5 else "1969-12-31", -i, None]


def expect(i, n):
    if i % 7 == 3:
        return [None] * len(NAMES)
    return [9007199254740993 + i, i / 4, i % 3 == 0, dt.date(2026, 12, 24), Decimal(f"{-i}.05"), Decimal("12345678901234567890123456789012.123456"),
            dt.datetime(2026, 12, 24, 10, 11, 12, 123000), "2026-12-24 10:11:12.123456789", f"é✓ {i}", "[1, null]", ("10000-01-01" if i == 5 else "1969-12-31") if n > 5 else dt.date(1969, 12, 31), -i, None]


readers = []
def reader(f):
    try: __import__(f.__name__); readers.append(f)
    except ImportError: pass
@reader
def pyarrow(p):
    import pyarrow.parquet as pq
    t = pq.read_table(p); return t.column_names, list(zip(*[c.to_pylist() for c in t.columns]))
@reader
def duckdb(p):
    import duckdb
    c = duckdb.execute(f"select * from read_parquet('{p}')"); return [x[0] for x in c.description], c.fetchall()
@reader
def polars(p):
    import polars
    t = polars.read_parquet(p); return t.columns, t.rows()

parquet.GROUP = 1000
for n in (0, 1, 8, 2503):
    path = Path(os.environ["QHUTCH_HOME"], f"t{n}.parquet").as_posix()
    with open(path, "wb") as f:
        export.write(Fake(n), "parquet", f)
    raw = Path(path).read_bytes()
    assert raw[:4] == raw[-4:] == b"PAR1"
    for r in readers:
        names, rows = r(path)
        assert names == NAMES[:11] + ["id_2", "empty"], names
        assert len(rows) == n, (r.__name__, len(rows), n)
        for i, row in enumerate(rows):
            for name, a, b in zip(names, row, expect(i, n)):
                assert a == b or (name == "d" and i == 1 and a != a), (r.__name__, n, i, name, a, b)
print("Parquet checks passed, read back with", ", ".join(r.__name__ for r in readers) or "no reader installed")
