"""Add saved queries to a Trino table as new rows. Like the Google Sheet, the table is an archive: nothing here changes
or deletes a row. The connection, the table and what goes into each column are chosen once."""
import re
from datetime import date, datetime

from .push import plain, role
from .trino import LoginNeeded, TrinoError

FROM = ("", "date", "title", "project", "requester", "notes", "sql", "text")
NEW = [("saved_on", "date", "date"), ("title", "varchar", "title"), ("project", "varchar", "project"), ("requested_by", "varchar", "requester"),
       ("notes", "varchar", "notes"), ("query", "varchar", "sql")]
MAX_SQL = 900_000  # Trino refuses statements over 1,000,000 characters


class TableError(Exception):
    code = None


class SetupNeeded(TableError):
    """The page answers this by opening the setup."""
    code = "setup"


def split(name):
    """catalog, schema and table, each possibly in double quotes."""
    parts = re.findall(r'\s*("(?:[^"]|"")+"|[^".\s]+)\s*(?:\.|$)', name or "")
    if len(parts) != 3 or re.sub(r"\s", "", ".".join(parts)) != re.sub(r"\s", "", name):
        raise TableError("Enter the catalog, the schema and the table.")
    return [p[1:-1].replace('""', '"') if p[0] == '"' else p.lower() for p in parts]


ident = lambda x: '"' + x.replace('"', '""') + '"'
full = lambda parts: ".".join(map(ident, parts))
text = lambda v: "'" + v.replace("'", "''") + "'"


def guess(name, kind):
    n = plain(name.replace("_", " "))
    if n in ("query", "sql", "sql text", "query text", "sql query", "statement"):
        return "sql"
    r = role(name.replace("_", " ")) or ("date" if re.fullmatch(r"(saved|created|added|updated)( on| at)?", n) else "")
    return r if fits(r, kind) else ""


def fits(source, kind):
    """Whether this can go into a column of this type."""
    if not source:
        return True
    return bool(re.match(r"(var)?char\b", kind) or source == "date" and re.match(r"(date|timestamp)\b", kind))


def columns(client, name):
    """The table's columns as Trino has them now, or None when there is no such table."""
    try:
        rows = client.rows("DESCRIBE " + full(split(name)), interactive=True)[1]
    except TrinoError as e:
        if e.info.get("errorName") in ("TABLE_NOT_FOUND", "NOT_FOUND") or "does not exist" in str(e) and "chema" not in str(e):
            return None
        raise
    return [{"name": r[0], "type": r[1], "guess": guess(r[0], r[1])} for r in rows]


def create_sql(name):
    return f"CREATE TABLE {full(split(name))} (\n" + ",\n".join(f"  {ident(n)} {t}" for n, t, _ in NEW) + "\n)"


def check(setup, cols):
    """The setup against the table as it is now. Returns [(column, type, from, fixed text)] for the columns to fill."""
    have, out = {c["name"]: c["type"] for c in cols}, []
    for f in setup["fields"]:
        if not f["from"]:
            continue
        if f["name"] not in have:
            raise SetupNeeded(f'The column "{f["name"]}" is no longer in the table. Check the setup once more.')
        if not fits(f["from"], have[f["name"]]):
            raise SetupNeeded(f'The column "{f["name"]}" is {have[f["name"]]}, which can\'t hold this. Check the setup once more.')
        out.append((f["name"], have[f["name"]], f["from"], f.get("text") or ""))
    if not any(s == "sql" for _, _, s, _ in out):
        raise SetupNeeded("Choose which column gets the SQL.")
    return out


def value(kind, source, fixed, q):
    if source == "date":
        now = datetime.now()
        if kind.startswith("date"):
            return f"DATE '{date.today().isoformat()}'"
        return f"TIMESTAMP '{now:%Y-%m-%d %H:%M:%S}'" if kind.startswith("timestamp") else text(date.today().isoformat())
    v = (fixed if source == "text" else q.get(source) or "").strip()
    return text(v) if v else "NULL"


def insert_sql(name, use, queries):
    rows = ",\n".join("(" + ", ".join(value(t, s, f, q) for _, t, s, f in use) + ")" for q in queries)
    return f"INSERT INTO {full(split(name))} ({', '.join(ident(n) for n, *_ in use)})\nVALUES\n{rows}"


def add(client, setup, queries):
    """One INSERT for all of them, so a table isn't filled with tiny files. Sent once: never repeated by itself."""
    if not (setup or {}).get("table"):
        raise SetupNeeded("Choose the table first.")
    cols = columns(client, setup["table"])
    if cols is None:
        raise SetupNeeded("The table is no longer there. Choose or create one.")
    sql = insert_sql(setup["table"], check(setup, cols), queries)
    if len(sql) > MAX_SQL:
        raise TableError("That is too much text for one statement. Add fewer queries at a time." if len(queries) > 1 else "This query is too long for Trino to store in one go.")
    try:
        client.rows(sql, interactive=True)
    except LoginNeeded:
        raise
    except TrinoError as e:
        if e.info:  # Trino itself said no, so nothing was added
            raise TableError(f"Trino did not add it: {e}")
        raise TableError(f"The connection broke while adding, so the row may or may not be there. Look in the table before you add it again. ({e})")
