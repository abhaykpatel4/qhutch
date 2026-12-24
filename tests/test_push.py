"""Adding queries to a Google Sheet, against a sheet in memory. Run: python tests/test_push.py"""
import os, sys, tempfile
from datetime import date
from pathlib import Path

os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
from fake_sheet import LOG, SECTIONS, FakeGoogle
from studio import push
from studio.sheets import READ, WRITE, Google, SourceError
from studio.store import Store

URL = "https://docs.google.com/spreadsheets/d/" + "x" * 30
new = lambda **k: FakeGoogle({"core": SECTIONS, "log": LOG, **k})
today = (date.today() - date(1899, 12, 30)).days


def setup(g, tab, **change):
    """What the setup dialog saves when its guesses are accepted."""
    return {"url": URL, "tab": tab, "fields": [{"name": f["name"], "from": f["role"], "text": "", **change.get(f["name"], {})} for f in push.layout(g, URL, tab)["fields"]]}


def add(g, tab, sql="select 9", s=None, **q):
    return push.add(g, s or setup(g, tab), {"title": "T", "project": "", "requester": "", "notes": "", "sql": sql, **q})


# guesses for headers as people write them
assert [push.role(x) for x in ("Date", "Mail sub /Head", "Request by", "What Why", "Notes(if any)", "Ownership", "Project name", "Requested by", "Update")] == \
    ["date", "title", "requester", "", "notes", "", "project", "requester", ""]

# into the middle of a tab: lands under its project, everything below moves down, nothing is lost
g = new()
lay = push.layout(g, URL, "core")
assert lay["kind"] == "sections" and lay["projects"] == ["Payments", "Cards"], lay
r = add(g, "core", "=1+1", setup(g, "core", Ownership={"from": "text", "text": "Me"}), title="New one", notes="why", project="payments")
assert r["row"] == 5 and r["link"].endswith("#gid=1&range=A5")
assert g.grid("core") == SECTIONS[:4] + [["", "Me", "New one", "why", "=1+1"]] + SECTIONS[4:], g.grid("core")

# last project, new project, no project
g = new(); add(g, "core", project="Cards")
assert g.grid("core") == SECTIONS + [["", "", "T", "", "select 9"]]
g = new(); add(g, "core", project="Loans")
assert g.grid("core") == SECTIONS + [[], ["Loans"], ["", "", "T", "", "select 9"]]
g = new(); add(g, "core")
assert g.grid("core")[-1] == ["", "", "T", "", "select 9"]

# a dated log: a real date, the person who asked, and the long SQL column is not downloaded
g = new(); s = setup(g, "log"); g.reads.clear()
r = add(g, "log", s=s, title="Zepto", requester="Sam", notes="n")
assert g.grid("log") == LOG + [[today, "Zepto", "Sam", "", "n", "select 9"]], g.grid("log")
assert g.reads == ["A2:E", "F4:F"] and r["people"] == ["Ana", "Sam"], (g.reads, r["people"])
g = new(log=LOG + [["", "", "", "", "", "only sql"]]); add(g, "log")  # a last row with nothing but a query stays above
assert g.grid("log")[3:] == [["", "", "", "", "", "only sql"], [today, "T", "", "", "", "select 9"]], g.grid("log")

# a Project column
P = [["Project", "Title", "SQL"], ["A", "one", "select 1"]]
g = new(p=P); add(g, "p", project="B", title="two", sql="select 2")
assert g.grid("p") == P + [["B", "two", "select 2"]]

# set up once: moved columns are followed, changed ones ask again and write nothing
g = new(); s = setup(g, "log")
moved = [[r[2], r[0], r[1], *r[3:]] for r in LOG]
g = new(log=moved); add(g, "log", s=s, requester="Sam")
assert g.grid("log")[-1] == ["Sam", today, "T", "", "", "select 9"], g.grid("log")[-1]
for head in (["Date", "Subject line", *LOG[0][2:]], ["Date", *LOG[0][2:]], None):
    g = FakeGoogle({"log": [head, *LOG[1:]]}) if head else FakeGoogle({"other": LOG})
    before = {t: g.grid(t) for t in g.t}
    try: add(g, "log", s=s); raise SystemExit("should ask for the setup")
    except push.SetupNeeded: assert {t: g.grid(t) for t in g.t} == before
try: push.add(new(), {}, {"sql": "x"}); raise SystemExit("should ask for the setup")
except push.SetupNeeded: pass

# a full tab grows; a long query continues to the right
g = FakeGoogle({"core": SECTIONS}, rows=len(SECTIONS), cols=6)
sql = "\n".join(f"select {i} -- {'x' * 80}" for i in range(1500))
add(g, "core", sql, project="Cards")
cells = g.grid("core")[-1][4:]
assert len(cells) == 3 and "".join(cells) == sql and max(map(len, cells)) <= 50000

# clear errors
for tab, rows in (("empty", []), ("noquery", [["a", "b"]])):
    try: push.layout(new(**{tab: rows}), URL, tab); raise SystemExit("should fail")
    except SourceError as e: assert "Query" in str(e)

# editing is asked for only when needed, and known afterwards
st = Store(); st.save_settings({"googleClientId": "id"}); go = Google(st)
from urllib.parse import parse_qs, urlsplit
scope = lambda w: parse_qs(urlsplit(go.start("http://127.0.0.1/cb", w)).query)["scope"][0]
assert (scope(False), scope(True)) == (READ, WRITE)
st.secret_set("google:refresh", "r"); assert not go.can_write()
st.put("googleScope", READ); assert not go.can_write()
st.put("googleScope", WRITE); assert go.can_write()
print("Sheet checks passed")
