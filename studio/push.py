"""Add a query to a Google Sheet as a new row. The sheet is an archive: nothing here changes or deletes a row.

The tab and what goes into each column are chosen once. Three layouts are understood, from the header row:
  sections  column A has no header; a row with only column A filled is a project heading
  project   a column called Project
  log       neither; new rows go at the end
Rows are always inserted, in a single request, so nothing in the sheet is overwritten.
"""
import re
from datetime import date

from .sheets import SourceError, sheet_id

CELL_MAX = 49000  # Google allows 50,000 characters in a cell
QUERY = {"query", "sql", "sql query", "trino query", "queries"}
FROM = ("", "date", "title", "project", "requester", "notes", "text")  # what a column can be filled with
ROLES = [("project", {"project"}), ("requester", {"requester", "requestor", "requested", "request by", "asked by", "stakeholder"}),
         ("title", {"head", "title", "name", "heading", "subject"}), ("notes", {"notes", "note", "description", "comments", "remarks"}),
         ("date", {"date", "day", "created"})]


class SetupNeeded(SourceError):
    """The page answers this by opening the setup."""
    code = "setup"


def plain(name):
    return " ".join(re.findall(r"\w+", name.lower()))


def role(name):
    """A first guess at what a column holds: 'Mail sub /Head' is a title, 'Notes(if any)' notes."""
    n = plain(name)
    return next((r for r, words in ROLES if any(f" {w} " in f" {n} " for w in words)), "")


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
    q = next((i for i, h in enumerate(head) if plain(h) in QUERY), None)
    if q is None:
        raise SourceError('This tab has no column called "Query" or "SQL" in its first row. Choose another tab, or add one.')
    fields = [{"col": i, "name": h, "role": role(h)} for i, h in enumerate(head[:q]) if h]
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


def plan(lay, tab, values, project, sql):
    """The batchUpdate requests for one query, and the 0-based row it lands on. values: {column: (from, text)}"""
    q, sid, req = lay["query"], tab["id"], []
    parts = split_cell(sql)
    width = q + len(parts)
    row = [{} for _ in range(width)]
    for col, (kind, v) in values.items():
        row[col] = cell(v.strip(), kind == "date")
    for i, p in enumerate(parts):
        row[q + i] = cell(p)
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
    else:
        after_heading = at - 1 in [s["row"] for s in lay["sections"].values()]
        req.append({"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS", "startIndex": at, "endIndex": at + len(rows)},
                                        "inheritFromBefore": at > 1 and not after_heading}})
    for i, r in enumerate(rows):
        if any(r):
            req.append(put(sid, at + i, [r]))
    return req, at + len(rows) - 1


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
    head = read("1:1")[:1]
    lay = parse(head)
    q = lay["query"]
    if lay["kind"] == "sections" or q == 0:  # telling headings from queries needs every column
        lay = parse(head + read(f"A2:{letter(q)}"))
    else:  # a long log: leave out the SQL, which can be many megabytes, and look only below the last row
        rows = read(f"A2:{letter(q - 1)}")
        lay = parse(head + rows)
        below = read(f"{letter(q)}{lay['last'] + 2}:{letter(q)}")
        lay["last"] += max((i + 1 for i, r in enumerate(below) if any(str(c).strip() for c in r)), default=0)
        lay["people"] = people(lay, rows)
        return lay
    lay["people"] = []
    return lay


def people(lay, rows):
    """Names already in the 'Request by' column, latest first, to choose from when saving."""
    col = next((f["col"] for f in lay["fields"] if f["role"] == "requester"), None)
    if col is None:
        return []
    return list(dict.fromkeys(str(r[col]).strip() for r in reversed(rows) if len(r) > col and str(r[col]).strip()))[:200]


def match(setup, lay):
    """{column: (from, text)} for the tab as it is now. Columns are found by name, so they may have moved."""
    want = {}
    for f in setup["fields"]:
        want.setdefault(f["name"], []).append(f)
    out = {}
    for f in lay["fields"]:
        if not want.get(f["name"]):
            raise SetupNeeded(f'The sheet has a new column, "{f["name"]}". Check the setup once more.')
        s = want[f["name"]].pop(0)
        if s["from"]:
            out[f["col"]] = (s["from"], s.get("text") or "")
    gone = next((n for n, left in want.items() if any(f["from"] for f in left)), None)
    if gone:
        raise SetupNeeded(f'The column "{gone}" is no longer in the sheet. Check the setup once more.')
    return out


def add(google, setup, query):
    """query: title, project, requester, notes, sql"""
    if not (setup or {}).get("url"):
        raise SetupNeeded("Choose the sheet first.")
    if not query["sql"].strip():
        raise SourceError("There is no SQL to add.")
    url, title = setup["url"], setup["tab"]
    tab = next((t for t in tabs(google, url)["tabs"] if t["title"] == title), None)
    if not tab:
        raise SetupNeeded(f'The tab "{title}" is no longer in the sheet. Choose another.')
    lay = layout(google, url, title)
    have = {**query, "date": date.today().isoformat()}
    values = {c: (kind, text if kind == "text" else have.get(kind) or "") for c, (kind, text) in match(setup, lay).items()}
    project = (query.get("project") or "").strip()
    project = next((p for p in lay["projects"] if p.lower() == project.lower()), project)
    req, row = plan(lay, tab, values, project, query["sql"])
    google.call("POST", sheet_id(url) + ":batchUpdate", {"requests": req})
    return {"row": row + 1, "tab": title, "link": f"https://docs.google.com/spreadsheets/d/{sheet_id(url)}/edit#gid={tab['id']}&range=A{row + 1}",
            "projects": lay["projects"], "people": lay["people"]}
