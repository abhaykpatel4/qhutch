"""Pivot table over a fetched result. Reads every fetched row once, with exact sums for whole numbers and decimals."""
import datetime as dt, re
from decimal import Decimal, localcontext

from .trino import cell_text, is_numeric, to_number

AGGS = {"count", "filled", "distinct", "sum", "avg", "min", "max"}
BY = {"", "day", "week", "month", "quarter", "year"}
MAX_ROWS, MAX_COLS, MAX_DISTINCT = 20000, 200, 3_000_000


class PivotError(ValueError):
    pass


def period(text, by):
    """The day, week (its Monday), month, quarter or year a date falls in. Anything that isn't a date stays as it is."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)(?!\d)", text)
    if not m or not by:
        return text
    if by == "week":
        try:
            d = dt.date(*map(int, m.groups()))
            return (d - dt.timedelta(days=d.weekday())).isoformat()
        except (ValueError, OverflowError):
            return text
    return {"day": m[0], "month": m[0][:7], "quarter": f"{m[1]}-Q{(int(m[2]) + 2) // 3}", "year": m[1]}[by]


def text(x):
    """Numbers travel as text, so that long sums keep every digit."""
    if isinstance(x, Decimal):
        return format(x, "f")
    if isinstance(x, float):
        return format(x, ".15g")
    return None if x is None else str(x)


def pivot(run, spec):
    n = len(run.columns)
    num = [is_numeric(c["type"]) for c in run.columns]

    def group(items, most):
        out = [(int(x["col"]), x.get("by") or "") for x in items]
        if len(out) > most or any(not 0 <= c < n or by not in BY for c, by in out):
            raise PivotError("Unknown column.")
        return out

    rows, cols = group(spec.get("rows") or [], 3), group(spec.get("cols") or [], 1)
    vals = [(x["agg"], None if x["agg"] == "count" else int(x["col"])) for x in spec.get("values") or []][:6]
    if not vals or any(a not in AGGS or (c is not None and not 0 <= c < n) for a, c in vals):
        raise PivotError("Choose a value.")
    if any(a in ("sum", "avg") and not num[c] for a, c in vals):
        raise PivotError("Sum and average need a number column.")

    used = {c for _, c in vals if c is not None}
    numbers = {c for a, c in vals if a in ("sum", "avg", "min", "max") and num[c]}
    cells, names, seen = {}, {}, 0

    def key(row, fields):
        out = []
        for c, by in fields:
            v = row[c]
            if v is not None:
                t = cell_text(v)
                k = (c, by, t)
                v = names.get(k)
                if v is None:
                    v = period(t, by)
                    if len(names) < 200000:
                        names[k] = v
            out.append(v)
        return tuple(out)

    def fresh():
        return [set() if a == "distinct" else [0, 0] if a in ("sum", "avg") else [None] if a in ("min", "max") else [0] for a, _ in vals]

    row_keys, col_keys = set(), set()
    with localcontext() as ctx:
        ctx.prec = 80
        for row in run.iter_rows():
            r, c = key(row, rows), key(row, cols)
            if r not in row_keys:
                row_keys.add(r)
                if len(row_keys) > MAX_ROWS:
                    raise PivotError(f"More than {MAX_ROWS:,} different rows. Choose a column with fewer different values, or group dates by month.")
            if c not in col_keys:
                col_keys.add(c)
                if len(col_keys) > MAX_COLS:
                    raise PivotError(f"More than {MAX_COLS} different columns. Put that field under Rows instead.")
            got = {}
            for i in used:
                v = row[i]
                if v is not None and i in numbers:
                    v = to_number(v)
                    if v != v:  # NaN
                        v = None
                got[i] = v
            for at in ((r, c), (r, None), (None, c), (None, None)) if cols else ((r, c), (None, c)):
                cell = cells.get(at)
                if cell is None:
                    cell = cells[at] = fresh()
                for s, (a, i) in zip(cell, vals):
                    if a == "count":
                        s[0] += 1
                        continue
                    v = got[i]
                    if v is None:
                        continue
                    if a in ("sum", "avg"):
                        s[0] += v
                        s[1] += 1
                    elif a == "filled":
                        s[0] += 1
                    elif a == "distinct":
                        t = cell_text(v)
                        if t not in s:
                            s.add(t)
                            seen += 1
                            if seen > MAX_DISTINCT:
                                raise PivotError("Too many different values to count here. Count them in the query with COUNT(DISTINCT …).")
                    else:
                        v = v if i in numbers else cell_text(v)
                        if s[0] is None or (v < s[0] if a == "min" else v > s[0]):
                            s[0] = v

        def done(at):
            cell = cells.get(at)
            if cell is None:
                return [None] * len(vals)
            out = []
            for s, (a, _) in zip(cell, vals):
                if a == "distinct":
                    out.append(str(len(s)))
                elif a == "sum":
                    out.append(text(s[0]) if s[1] else None)
                elif a == "avg":
                    x = s[0] / s[1] if isinstance(s[0], float) and s[1] else Decimal(s[0]) / s[1] if s[1] else None
                    out.append(text(x) if x is None or isinstance(x, float) else text(round(x, 6).normalize() if x else Decimal(0)))
                else:
                    out.append(text(s[0]))
            return out

        def order(fields):
            """By number, else by name; empty values last."""
            def one(v, f):
                if v is None:
                    return (2, 0, "")
                if num[f[0]] and not f[1]:
                    x = to_number(v)
                    return (0, x, "") if x == x else (1, 0, v)
                return (0, 0, v.casefold()) if not num[f[0]] else (1, 0, v)
            return lambda k: tuple(one(v, f) for v, f in zip(k, fields))

        rk, ck = sorted(row_keys, key=order(rows)), sorted(col_keys, key=order(cols))
        return {"cols": [list(c) for c in ck] if cols else [], "rows": [{"key": list(r), "cells": [done((r, c)) for c in ck], "total": done((r, None)) if cols else None} for r in rk],
                "colTotals": [done((None, c)) for c in ck], "grand": done((None, None)) if cols else None, "n": run.nrows, "capped": run.capped}
