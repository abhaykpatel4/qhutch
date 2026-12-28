"""Put a result into a new Google Sheet. It only ever writes to the sheet it has just made."""
import json, math, re, time
from datetime import date

from .sheets import SourceError
from .trino import cell_text, is_numeric

MAX_CELLS = 10_000_000  # Google's limit for one spreadsheet
MAX_TEXT = 49_999       # and 50,000 characters for one cell
PART = 2_000_000        # Google suggests about 2 MB a request
PLAIN = re.compile(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?")


class TooBig(SourceError):
    code = "big"


def value(v, kind):
    """One cell. Numbers keep 15 digits in a sheet, so longer IDs go in as text. RAW input never becomes a formula."""
    if v is None or isinstance(v, bool):
        return v
    t = cell_text(v)
    if kind == "number" and PLAIN.fullmatch(t) and ("e" in t.lower() or isinstance(v, float) or len(re.sub(r"\D", "", t)) <= 15):
        n = float(t)
        return (int(t) if re.fullmatch(r"-?\d+", t) else n) if math.isfinite(n) else t
    if kind == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", t) and t >= "1900-01-01":
        return (date.fromisoformat(t) - date(1899, 12, 30)).days
    return t[:MAX_TEXT]


def create(google, run, title, part=PART):
    """Makes the sheet and fills it. Returns its link, the rows written and how many long cells were cut."""
    ncol, nrow = len(run.columns), run.nrows
    if not ncol:
        raise SourceError("This result has no rows to put in a sheet.")
    if (nrow + 1) * ncol > MAX_CELLS:
        raise TooBig(f"Google Sheets holds 10 million cells, and this result has {nrow * ncol:,}. Download it as CSV or Parquet instead.")
    kinds = ["number" if is_numeric(c["type"]) else "date" if c["type"] == "date" else "text" for c in run.columns]
    d = google.call("POST", "", {
        "properties": {"title": title},
        "sheets": [{"properties": {"sheetId": 0, "title": "Result", "gridProperties": {"rowCount": max(nrow + 1, 2), "columnCount": ncol, "frozenRowCount": 1}},
                    "data": [{"rowData": [{"values": [{"userEnteredValue": {"stringValue": c["name"]}, "userEnteredFormat": {"textFormat": {"bold": True}}} for c in run.columns]}]}]}]})
    sid = d["spreadsheetId"]
    link = f"https://docs.google.com/spreadsheets/d/{sid}/edit"
    at, cut, rows, size = 2, 0, [], 0

    def send():
        nonlocal at, rows, size
        if rows:
            write(google, sid, at, rows)
            at, rows, size = at + len(rows), [], 0

    try:
        dates = [i for i, k in enumerate(kinds) if k == "date"]
        if dates and nrow:
            google.call("POST", sid + ":batchUpdate", {"requests": [{"repeatCell": {
                "range": {"sheetId": 0, "startRowIndex": 1, "startColumnIndex": i, "endColumnIndex": i + 1},
                "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}}, "fields": "userEnteredFormat.numberFormat"}} for i in dates]})
        for r in run.iter_rows():
            row = [value(v, k) for v, k in zip(r, kinds)]
            cut += sum(1 for v, x in zip(r, row) if isinstance(x, str) and len(x) == MAX_TEXT and len(cell_text(v)) > MAX_TEXT)
            rows.append(row)
            size += len(json.dumps(row))
            if size >= part:
                send()
        send()
    except (SourceError, OSError) as e:
        raise SourceError(f"The new sheet \"{title}\" in your Google Drive has only {at - 2:,} of {nrow:,} rows, because something went wrong: {e}") from e
    return {"link": link, "rows": nrow, "cut": cut}


def write(google, sid, at, rows, waits=(5, 15, 30, 60)):
    """Always the same cells, so asking again after a busy answer or a dropped connection can't double a row."""
    for wait in (*waits, None):
        try:
            return google.call("POST", sid + "/values:batchUpdate", {"valueInputOption": "RAW", "data": [{"range": f"Result!A{at}", "values": rows}]})
        except (SourceError, OSError) as e:
            if wait is None or not (isinstance(e, OSError) or getattr(e, "busy", False)):
                raise
            time.sleep(wait)
