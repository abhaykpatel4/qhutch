"""Adding queries to a Google Sheet, against a sheet in memory. Run: python tests/test_push.py"""
import os, sys, tempfile
from pathlib import Path

os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
from fake_sheet import LOG, SECTIONS, FakeGoogle
from studio import push
from studio.sheets import READ, WRITE, Google, SourceError
from studio.store import Store

URL = "https://docs.google.com/spreadsheets/d/" + "x" * 30
new = lambda **k: FakeGoogle({"core": SECTIONS, "log": LOG, **k})

# into the middle of a tab: lands under its project, everything below moves down, nothing is lost
g = new()
lay = push.layout(g, URL, "core")
assert lay["kind"] == "sections" and lay["projects"] == ["Payments", "Cards"], lay
assert [f["name"] for f in lay["fields"]] == ["Ownership", "Head", "Notes"]
r = push.add(g, URL, "core", {"1": "Me", "2": "New one", "3": "why"}, "Payments", "=1+1")
assert r["row"] == 5 and r["link"].endswith("#gid=1&range=A5")
assert g.grid("core") == SECTIONS[:4] + [["", "Me", "New one", "why", "=1+1"]] + SECTIONS[4:], g.grid("core")

# last project, new project, no project
g = new(); push.add(g, URL, "core", {"2": "T"}, "Cards", "select 9")
assert g.grid("core") == SECTIONS + [["", "", "T", "", "select 9"]]
g = new(); push.add(g, URL, "core", {"2": "T"}, "Loans", "select 9")
assert g.grid("core") == SECTIONS + [[], ["Loans"], ["", "", "T", "", "select 9"]]
g = new(); push.add(g, URL, "core", {"2": "T"}, "", "select 9")
assert g.grid("core")[-1] == ["", "", "T", "", "select 9"]

# a dated log: a real date, not text
g = new(); assert push.layout(g, URL, "log")["kind"] == "log"
push.add(g, URL, "log", {"0": "2024-03-20", "1": "Tracker", "2": "Sam"}, "", "select 2")
assert g.grid("log") == LOG + [[45371, "Tracker", "Sam", "", "", "select 2"]], g.grid("log")

# a Project column
P = [["Project", "Title", "SQL"], ["A", "one", "select 1"]]
g = new(p=P); push.add(g, URL, "p", {"1": "two"}, "B", "select 2")
assert g.grid("p") == P + [["B", "two", "select 2"]]

# a new tab copies the columns; a full tab grows; a long query continues to the right
g = new(); r = push.add(g, URL, "core", {"2": "T"}, "Loans", "select 9", "Loans")
assert g.grid("Loans") == [SECTIONS[0][:5], ["Loans"], ["", "", "T", "", "select 9"]], g.grid("Loans")
g = FakeGoogle({"core": SECTIONS}, rows=len(SECTIONS), cols=6)
sql = "\n".join(f"select {i} -- {'x' * 80}" for i in range(1500))
push.add(g, URL, "core", {"2": "Long"}, "Cards", sql)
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
