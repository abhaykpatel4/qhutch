"""Write a result as Parquet with the standard library only, so every copy of the app can do it.
Plain encoding, gzip, one page per column in groups of rows. Values that don't fit their type turn the column into text."""
import datetime as dt, re, struct, zlib
from decimal import Decimal

from .trino import cell_text

GROUP = 20000
BOOL, INT32, INT64, DOUBLE, BYTES, FIXED = 0, 1, 2, 5, 6, 7
EPOCH = dt.datetime(1970, 1, 1)


# --- Thrift compact protocol: just what the file's headers need
def varint(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


zig = lambda n: varint(n << 1 if n >= 0 else (-n << 1) - 1)


def val(kind, v):
    if kind == "i32" or kind == "i64":
        return zig(v)
    if kind == "str":
        b = v.encode()
        return varint(len(b)) + b
    if kind == "struct":
        return v
    of, items = v  # list
    code = {"i32": 5, "i64": 6, "str": 8, "struct": 12}[of]
    return (bytes([len(items) << 4 | code]) if len(items) < 15 else bytes([0xF0 | code]) + varint(len(items))) + b"".join(val(of, x) for x in items)


def struct_(*fields):
    """fields: (id, kind, value) in order of id; None values are left out."""
    out, last = b"", 0
    for i, kind, v in fields:
        if v is None:
            continue
        code = (1 if v else 2) if kind == "bool" else {"i32": 5, "i64": 6, "str": 8, "list": 9, "struct": 12}[kind]
        out += bytes([(i - last) << 4 | code]) + (b"" if kind == "bool" else val(kind, v))
        last = i
    return out + b"\0"


# --- column types
class Col:
    def __init__(self, name, t, as_text):
        self.name, self.size, self.prec, self.scale = name, None, None, None
        self.conv, self.logical = None, None
        t = t.lower()
        dec, ts = re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", t), re.fullmatch(r"timestamp(?:\((\d+)\))?", t)
        if as_text:
            t = "text"
        if re.fullmatch(r"tinyint|smallint|integer|bigint", t):
            self.kind, self.pack = INT64, lambda v: struct.pack("<q", int(v))
        elif t in ("double", "real"):
            self.kind, self.pack = DOUBLE, lambda v: struct.pack("<d", float(v))
        elif t == "boolean":
            self.kind, self.pack = BOOL, None
        elif t == "date":
            self.kind, self.conv, self.logical = INT32, 6, struct_((6, "struct", struct_()))
            self.pack = lambda v: struct.pack("<i", (dt.date.fromisoformat(v) - EPOCH.date()).days)
        elif not as_text and dec:
            self.prec, self.scale = int(dec[1]), int(dec[2])
            self.kind, self.size = FIXED, ((10 ** self.prec).bit_length() + 8) // 8
            self.conv, self.logical = 5, struct_((5, "struct", struct_((1, "i32", self.scale), (2, "i32", self.prec))))
            self.pack = self.decimal
        elif not as_text and ts and int(ts[1] or 3) <= 6:
            # a time without a zone, in microseconds
            self.kind, self.logical = INT64, struct_((8, "struct", struct_((1, "bool", False), (2, "struct", struct_((2, "struct", struct_()))))))
            self.pack = lambda v: struct.pack("<q", (dt.datetime.fromisoformat(re.sub(r"\.(\d+)$", lambda m: "." + m[1].ljust(6, "0"), v)) - EPOCH) // dt.timedelta(microseconds=1))
        else:
            self.kind, self.conv, self.logical = BYTES, 0, struct_((1, "struct", struct_()))
            self.pack = self.text

    def decimal(self, v):
        sign, digits, exp = Decimal(str(v)).as_tuple()
        n, shift = int("".join(map(str, digits))), exp + self.scale
        if shift < 0:
            raise ValueError("more decimals than the type allows")
        n *= 10 ** shift
        return (-n if sign else n).to_bytes(self.size, "big", signed=True)

    @staticmethod
    def text(v):
        b = cell_text(v).encode("utf-8", "replace")
        return struct.pack("<I", len(b)) + b

    def schema(self):
        return struct_((1, "i32", self.kind), (2, "i32", self.size), (3, "i32", 1), (4, "str", self.name), (6, "i32", self.conv),
                       (7, "i32", self.scale), (8, "i32", self.prec), (10, "struct", self.logical))

    def page(self, vals):
        some = [v for v in vals if v is not None]
        levels = varint((len(vals) + 7) // 8 << 1 | 1) + bits(v is not None for v in vals)
        body = struct.pack("<I", len(levels)) + levels + (bits(some) if self.kind == BOOL else b"".join(map(self.pack, some)))
        z = zlib.compressobj(4, zlib.DEFLATED, 31)
        small = z.compress(body) + z.flush()
        head = struct_((1, "i32", 0), (2, "i32", len(body)), (3, "i32", len(small)),
                       (5, "struct", struct_((1, "i32", len(vals)), (2, "i32", 0), (3, "i32", 3), (4, "i32", 3))))
        return head + small, len(head) + len(body)


def bits(flags):
    """One bit each, lowest first, padded to whole bytes."""
    flags = list(flags)
    return bytes(sum(bool(f) << k for k, f in enumerate(flags[i:i + 8])) for i in range(0, len(flags), 8))


class TooWide(Exception):
    pass


def write(run, out, names, by):
    text = set()
    while True:
        try:
            return _write(run, out, names, by, text)
        except TooWide as e:
            text.add(e.args[0])
            out.seek(0)
            out.truncate()


def _write(run, out, names, by, text):
    cols = [Col(n, c["type"], i in text) for i, (n, c) in enumerate(zip(names, run.columns))]
    out.write(b"PAR1")
    at, groups, total = 4, [], 0

    def flush(rows):
        nonlocal at, total
        chunks, size = [], 0
        for i, c in enumerate(cols):
            try:
                data, raw = c.page([r[i] for r in rows])
            except (ValueError, OverflowError, ArithmeticError, TypeError, struct.error):
                if c.kind == BYTES:
                    raise
                raise TooWide(i)
            out.write(data)
            meta = struct_((1, "i32", c.kind), (2, "list", ("i32", [0, 3])), (3, "list", ("str", [c.name])), (4, "i32", 2), (5, "i64", len(rows)),
                           (6, "i64", raw), (7, "i64", len(data)), (9, "i64", at))
            chunks.append(struct_((2, "i64", at), (3, "struct", meta)))
            at += len(data)
            size += raw
        groups.append(struct_((1, "list", ("struct", chunks)), (2, "i64", size), (3, "i64", len(rows))))
        total += len(rows)

    rows = []
    for r in run.iter_rows():
        rows.append(r)
        if len(rows) == GROUP:
            flush(rows)
            rows = []
    if rows:
        flush(rows)
    root = struct_((4, "str", "schema"), (5, "i32", len(cols)))
    foot = struct_((1, "i32", 2), (2, "list", ("struct", [root] + [c.schema() for c in cols])), (3, "i64", total),
                   (4, "list", ("struct", groups)), (6, "str", by))
    out.write(foot + struct.pack("<I", len(foot)) + b"PAR1")
