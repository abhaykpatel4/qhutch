"""Write a result as CSV, Excel, a zipped CSV, Parquet or JSON lines."""
import csv, io, json, re, time, zipfile
from xml.sax.saxutils import escape

from . import parquet
from .brand import NAME, VERSION
from .trino import cell_text, is_numeric

MIME = {"csv": "text/csv; charset=utf-8", "zip": "application/zip",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "jsonl": "application/x-ndjson; charset=utf-8", "parquet": "application/vnd.apache.parquet"}
BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
MAX_ROWS = 1_048_575


def write(run, fmt, out, name="result.zip"):
    """name: what the download is called; a zip names the CSV inside after it."""
    names = [c["name"] for c in run.columns]
    if fmt == "zip":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            inside = zipfile.ZipInfo(re.sub(r"\.zip$", "", name) + ".csv", time.localtime()[:6])
            inside.compress_type = zipfile.ZIP_DEFLATED
            inside.external_attr = 0o644 << 16
            with z.open(inside, "w", force_zip64=True) as f:
                write(run, "csv", f)
    elif fmt == "csv":
        t = io.TextIOWrapper(out, "utf-8-sig", newline="")
        w = csv.writer(t)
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
        parquet.write(run, out, unique(names), f"{NAME} {VERSION}")
    else:
        raise ValueError("Unknown format")


def unique(names):
    """Parquet needs different column names: a, a_2, a_3."""
    out = []
    for n in names:
        k, i = n, 2
        while k in out:
            k, i = f"{n}_{i}", i + 1
        out.append(k)
    return out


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
