"""Add a query to a Google Sheet, following the layout the chosen tab already has.

Three layouts are understood, from the tab's header row:
  sections  column A has no header; a row with only column A filled is a project heading
  project   a column called Project
  log       neither; new rows go at the end
Rows are always inserted, in a single request, so nothing in the sheet is overwritten.
"""
import random, re
from datetime import date

from .sheets import SourceError, sheet_id

CELL_MAX = 49000  # Google allows 50,000 characters in a cell
QUERY = {"query", "sql", "sql query", "trino query", "queries"}
ROLES = {"date": {"date", "created", "created on", "day", "added"}, "project": {"project", "project name"},
         "title": {"head", "title", "name", "query name", "heading"}, "notes": {"notes", "note", "description", "comments", "remarks"},
         "owner": {"ownership", "owner", "requester", "requested by", "author"}}
NEW_HEADER = ["", "Owner", "Title", "Notes", "Query"]


def role(name):
    n = " ".join(name.lower().split())
    return next((r for r, names in ROLES.items() if n in names), None)


def letter(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def parse(rows):
    """Layout of a tab from its rows, header first."""
    head = [str(c or "").strip() for c in (rows[0] if rows else [])]
    q = next((i for i, h in enumerate(head) if h.lower() in QUERY), None)
    if q is None:
        raise SourceError('This tab has no column called "Query" or "SQL" in its first row. Choose another tab, or add one.')
    fields = [{"col": i, "name": h, "role": role(h)} for i, h in enumerate(head) if h and i != q and (i < q or role(h))]
    body = [[str(c).strip() for c in r[:q + 1]] for r in rows[1:]]
    pcol = next((f["col"] for f in fields if f["role"] == "project"), None)
    out = {"head": head, "query": q, "fields": [f for f in fields if f["role"] != "project"], "projects": [], "sections": {}}
    used = [i + 1 for i, r in enumerate(body) if any(r)]  # 0-based sheet rows
    out["last"] = used[-1] if used else 0
    if pcol is not None:
        out.update(kind="project", pcol=pcol, projects=list(dict.fromkeys(r[pcol] for r in body if len(r) > pcol and r[pcol])))
    elif q > 0 and not head[0]:
        out["kind"] = "sections"
        cur = None
        for i in used:
            r = body[i - 1]
            if r[0] and not any(r[1:]):
                cur = r[0]
                out["sections"].setdefault(cur, {"row": i, "end": i})
                here = out["sections"][cur]
            if cur:
                here["end"] = i
        out["projects"] = list(out["sections"])
    else:
        out["kind"] = "log"
    return out


def split_cell(sql):
    """Long queries continue in the next columns."""
    out = []
    while len(sql) > CELL_MAX:
        cut = sql.rfind("\n", 1, CELL_MAX)
        cut = cut + 1 if cut > 0 else CELL_MAX
        out.append(sql[:cut])
        sql = sql[cut:]
    return out + [sql]


def cell(v, is_date=False):
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", v or "") if is_date else None
    if m:
        try:
            n = (date(*map(int, m.groups())) - date(1899, 12, 30)).days
            return {"userEnteredValue": {"numberValue": n}, "userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}}
        except ValueError:
            pass
    # stringValue is never read as a formula, whatever it starts with
    return {"userEnteredValue": {"stringValue": v}} if v else {}


def plan(lay, tab, values, project, sql, new_tab=None):
    """The batchUpdate requests for one query, and the 0-based row it lands on."""
    q, sid, req, rows = lay["query"], tab["id"], [], []
    parts = split_cell(sql)
    width = q + len(parts)
    row = [{} for _ in range(width)]
    roles = {f["col"]: f["role"] for f in lay["fields"]}
    for col, v in values.items():
        if int(col) in roles:
            row[int(col)] = cell(str(v).strip(), roles[int(col)] == "date")
    for i, p in enumerate(parts):
        row[q + i] = cell(p)
    if new_tab:
        sid = random.randrange(1, 2**31 - 1)
        req.append({"addSheet": {"properties": {"sheetId": sid, "title": new_tab, "gridProperties": {"rowCount": 1000, "columnCount": max(26, width), "frozenRowCount": 1}}}})
        head = [{**cell(h), "userEnteredFormat": {"textFormat": {"bold": True}}} for h in lay["head"][:q + 1]]
        req.append(put(sid, 0, [head]))
        lay = {**lay, "last": 0, "sections": {}, "projects": []}
        tab = {"rows": 1000, "cols": max(26, width)}
    if lay["kind"] == "project" and project:
        row[lay["pcol"]] = cell(project)
    if lay["kind"] == "sections" and project and project not in lay["sections"]:
        at = lay["last"] + 1
        rows = ([[]] if at > 1 else []) + [[{**cell(project), "userEnteredFormat": {"textFormat": {"bold": True}}}], row]
    else:
        at = lay["sections"][project]["end"] + 1 if lay["kind"] == "sections" and project else lay["last"] + 1
        rows = [row]
    if width > tab["cols"]:
        req.append({"appendDimension": {"sheetId": sid, "dimension": "COLUMNS", "length": width - tab["cols"]}})
    if at >= tab["rows"]:
        req.append({"appendDimension": {"sheetId": sid, "dimension": "ROWS", "length": at + len(rows) - tab["rows"]}})
    elif not new_tab:
        after_heading = at - 1 in [s["row"] for s in lay["sections"].values()]
        req.append({"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS", "startIndex": at, "endIndex": at + len(rows)},
                                        "inheritFromBefore": at > 1 and not after_heading}})
    for i, r in enumerate(rows):
        if any(r):
            req.append(put(sid, at + i, [r]))
    return req, at + len(rows) - 1, sid


def put(sid, row, rows):
    """Write only the cells that have something, so existing formats are left alone."""
    fmt = any("userEnteredFormat" in c for r in rows for c in r)
    if not fmt:
        return {"updateCells": {"start": {"sheetId": sid, "rowIndex": row, "columnIndex": 0}, "rows": [{"values": r} for r in rows], "fields": "userEnteredValue"}}
    return {"updateCells": {"start": {"sheetId": sid, "rowIndex": row, "columnIndex": 0}, "rows": [{"values": r} for r in rows],
                            "fields": "userEnteredValue,userEnteredFormat.numberFormat,userEnteredFormat.textFormat.bold"}}


def tabs(google, url):
    d = google.call("GET", sheet_id(url) + "?fields=properties.title,sheets.properties(sheetId,title,sheetType,gridProperties(rowCount,columnCount))")
    return {"title": d.get("properties", {}).get("title", ""), "tabs": [
        {"id": p["sheetId"], "title": p["title"], "rows": p["gridProperties"]["rowCount"], "cols": p["gridProperties"]["columnCount"]}
        for p in (s["properties"] for s in d["sheets"]) if p.get("sheetType", "GRID") == "GRID"]}


def layout(google, url, title):
    from urllib.parse import quote
    name = "'" + title.replace("'", "''") + "'!"
    read = lambda rng: google.call("GET", f"{sheet_id(url)}/values/{quote(name + rng, safe='')}").get("values", [])
    head = read("1:1")
    q = parse(head)["query"]
    return parse(head[:1] + read(f"A2:{letter(q)}"))


def add(google, url, title, values, project, sql, new_tab=None):
    if not sql.strip():
        raise SourceError("There is no SQL to add.")
    tab = next((t for t in tabs(google, url)["tabs"] if t["title"] == title), None)
    if not tab:
        raise SourceError(f'The tab "{title}" is no longer in the sheet.')
    req, row, sid = plan(layout(google, url, title), tab, values, (project or "").strip(), sql, (new_tab or "").strip() or None)
    google.call("POST", sheet_id(url) + ":batchUpdate", {"requests": req})
    return {"row": row + 1, "tab": new_tab or title, "link": f"https://docs.google.com/spreadsheets/d/{sheet_id(url)}/edit#gid={sid}&range=A{row + 1}"}
