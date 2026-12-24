"""Write a result as CSV, TSV, Excel, JSON lines or Parquet."""
import csv, io, json, re, zipfile
from xml.sax.saxutils import escape

from .trino import cell_text, is_numeric

MIME = {"csv": "text/csv; charset=utf-8", "tsv": "text/tab-separated-values; charset=utf-8",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "jsonl": "application/x-ndjson; charset=utf-8", "parquet": "application/vnd.apache.parquet"}
BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
MAX_ROWS = 1_048_575


def write(run, fmt, out):
    names = [c["name"] for c in run.columns]
    if fmt in ("csv", "tsv"):
        t = io.TextIOWrapper(out, "utf-8-sig" if fmt == "csv" else "utf-8", newline="")
        w = csv.writer(t, delimiter="," if fmt == "csv" else "\t")
        w.writerow(names)
        for r in run.iter_rows():
            w.writerow([cell_text(v) for v in r])
        t.flush(); t.detach()
    elif fmt == "jsonl":
        for r in run.iter_rows():
            out.write(json.dumps(dict(zip(names, r)), ensure_ascii=False).encode() + b"\n")
    elif fmt == "xlsx":
        xlsx(run, out)
    elif fmt == "parquet":
        parquet(run, out)
    else:
        raise ValueError("Unknown format")


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _text(ref, v, style=""):
    v = escape(BAD_XML.sub("", v)[:32767])
    return f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">{v}</t></is></c>'


def xlsx(run, out):
    cols = [_col(i) for i in range(len(run.columns))]
    num = [is_numeric(c["type"]) for c in run.columns]
    head = "".join(_text(f"{cols[i]}1", c["name"], ' s="1"') for i, c in enumerate(run.columns))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    nsheets = max(1, -(-run.nrows // MAX_ROWS))
    rows = run.iter_rows()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        names = [f"Result {i + 1}" if nsheets > 1 else "Result" for i in range(nsheets)] + ["Query"]
        for s in range(nsheets):
            with z.open(f"xl/worksheets/sheet{s + 1}.xml", "w", force_zip64=True) as f:
                f.write((f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetViews><sheetView workbookViewId="0">'
                         '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                         f'<sheetData><row r="1">{head}</row>').encode())
                n = 1
                for row in rows:
                    n += 1
                    cells = []
                    for i, v in enumerate(row):
                        if v is None:
                            continue
                        ref, t = f"{cols[i]}{n}", cell_text(v)
                        # Excel keeps 15 digits, so longer ids must stay text.
                        if num[i] and re.fullmatch(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", t) and \
                                (("e" in t.lower()) or isinstance(v, float) or len(re.sub(r"\D", "", t)) <= 15):
                            cells.append(f'<c r="{ref}"><v>{t}</v></c>')
                        else:
                            cells.append(_text(ref, t))
                    f.write(f'<row r="{n}">{"".join(cells)}</row>'.encode())
                    if n > MAX_ROWS:
                        break
                f.write(b"</sheetData></worksheet>")
        sql = "".join(f'<row r="{i + 1}">{_text(f"A{i + 1}", ln)}</row>' for i, ln in enumerate(run.sql.splitlines()[:MAX_ROWS]))
        z.writestr(f"xl/worksheets/sheet{nsheets + 1}.xml",
                   f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetData>{sql}</sheetData></worksheet>')
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        pk = "http://schemas.openxmlformats.org/package/2006"
        z.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8"?><workbook {ns} xmlns:r="{rel}"><sheets>' + "".join(
            f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{pk}/relationships">' + "".join(
            f'<Relationship Id="rId{i + 1}" Type="{rel}/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(len(names)))
            + f'<Relationship Id="rId{len(names) + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", f'<?xml version="1.0" encoding="UTF-8"?><styleSheet {ns}><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
                   '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill>'
                   '<patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="2"><xf xfId="0"/><xf xfId="0" fontId="1" applyFont="1"/></cellXfs></styleSheet>')
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{pk}/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("[Content_Types].xml", f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{pk}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(names))) + "</Types>")


def has_parquet():
    import importlib.util
    return importlib.util.find_spec("polars") is not None


def parquet(run, out):
    import polars as pl
    cols = list(zip(*run.iter_rows())) or [[] for _ in run.columns]
    series, seen = [], {}
    for c, vals in zip(run.columns, cols):
        t, name = c["type"], c["name"]
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = f"{name}_{seen[name]}"
        if re.match(r"(tinyint|smallint|integer|bigint)", t):
            s = pl.Series(name, vals, dtype=pl.Int64)
        elif t in ("double", "real"):
            s = pl.Series(name, [None if v is None else float(v) for v in vals], dtype=pl.Float64)
        elif t == "boolean":
            s = pl.Series(name, vals, dtype=pl.Boolean)
        else:
            s = pl.Series(name, [None if v is None else cell_text(v) for v in vals], dtype=pl.Utf8)
            m = re.match(r"decimal\((\d+),\s*(\d+)\)", t)
            if t == "date":
                s = s.str.to_date(strict=False)
            elif m:
                s = s.cast(pl.Decimal(int(m[1]), int(m[2])), strict=False)
        series.append(s)
    pl.DataFrame(series).write_parquet(out)
