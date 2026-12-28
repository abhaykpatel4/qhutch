"""End-to-end check of the server against the mock. Run: python tests/test_smoke.py"""
import csv, io, json, os, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
home = tempfile.mkdtemp()


def free_port():  # so the tests can run while a copy of the app is open
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return str(s.getsockname()[1])


MOCK, APP = free_port(), free_port()
env = {**os.environ, "QHUTCH_HOME": home, "QHUTCH_NO_TRAY": "1"}
mock = subprocess.Popen([sys.executable, ROOT / "tests/mock_trino.py", MOCK])
app = subprocess.Popen([sys.executable, ROOT / "app.py", "--port", APP, "--no-browser"], env=env, stdout=subprocess.DEVNULL)
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    for _ in range(50):
        try:
            info = json.loads(Path(home, "server.json").read_text()); break
        except (OSError, ValueError):
            time.sleep(0.1)
    base = f"http://127.0.0.1:{info['port']}"

    def api(path, body=None, token=info["token"]):
        r = urllib.request.Request(base + "/api/" + path, json.dumps(body or {}).encode(), {"X-Studio-Token": token})
        return json.loads(op.open(r).read())

    def run(sql, cap=None):
        rid = api("run", {"tab": "t1", "statements": [{"sql": sql}], "cap": cap})["runs"][0]
        while True:
            s = api("run/status", {"ids": [rid]})["runs"][0]
            if s["state"] not in ("waiting", "running"):
                return s
            time.sleep(0.05)

    try:
        api("state", token="wrong"); raise SystemExit("token not checked")
    except urllib.error.HTTPError as e:
        assert e.code == 403
    api("profile/save", {"profile": {"url": f"http://127.0.0.1:{MOCK}", "user": "me", "auth": "none", "catalog": "hive"}})
    s = run("SELECT * FROM hive.sales.x WHERE dt = 1")
    assert (s["state"], s["nrows"]) == ("finished", 40), s
    seen = json.loads(op.open(f"http://127.0.0.1:{MOCK}/seen").read())
    assert seen["X-Trino-Source"] == "qhutch" and seen["X-Trino-User"] == "me" and seen["X-Trino-Catalog"] == "hive"
    rows = api("run/rows", {"id": s["id"], "sort": 2, "desc": True})["rows"]
    assert rows[0][2] == "49.50" and isinstance(rows[0][0], str), rows[0]  # long ids keep every digit
    assert api("run/rows", {"id": s["id"], "find": "u7@"})["total"] == 4
    assert api("run/profile", {"id": s["id"]})["columns"][1]["nulls"] == 4
    for fmt in ("csv", "xlsx"):
        data = op.open(base + api("run/export", {"id": s["id"], "format": fmt})["url"]).read()
        if fmt == "csv":
            assert len(list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))) == 41
        else:
            assert b"9007199254741003" in zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml")
    plain = op.open(base + api("run/export", {"id": s["id"], "format": "csv"})["url"]).read()
    r = op.open(base + api("run/export", {"id": s["id"], "format": "zip", "name": "Mérged ✓"})["url"])
    z = zipfile.ZipFile(io.BytesIO(r.read()))  # one CSV, the very same bytes, named like the download
    assert r.headers["Content-Type"] == "application/zip" and z.testzip() is None and len(z.namelist()) == 1
    assert z.namelist()[0].startswith("Mérged") and z.namelist()[0].endswith(".csv") and z.read(z.namelist()[0]) == plain, z.namelist()
    try: api("run/export", {"id": s["id"], "format": "tsv"}); raise SystemExit("tab-separated is gone")
    except urllib.error.HTTPError as e: assert e.code == 400
    s = run("SELECT 1", cap=15)
    assert s["nrows"] == 15 and s["capped"]
    s = run("SELECT boom")
    assert s["state"] == "failed" and s["error"]["line"] == 1
    # Kill ends the query on the cluster at once, not only in the app
    rid = api("run", {"tab": "t3", "statements": [{"sql": "SELECT slow"}, {"sql": "SELECT 2"}]})["runs"]
    look = lambda: api("run/status", {"ids": rid})["runs"]
    while look()[0]["nrows"] < 10:
        time.sleep(0.05)
    t0 = time.time()
    api("run/cancel", {"ids": rid})
    while any(x["state"] in ("waiting", "running") for x in look()):
        time.sleep(0.05)
    a, b = look()
    assert (a["state"], a["killed"], b["state"]) == ("cancelled", True, "skipped") and time.time() - t0 < 2, (a, b)
    assert a["qid"] in json.loads(op.open(f"http://127.0.0.1:{MOCK}/seen").read())["killed"]
    # the offline page and its helper carry the name and the build the server reports
    build, get = api("state")["build"], lambda u: op.open(base + u).read().decode()
    assert "Server offline" in get("/offline.html") and "__" not in get("/offline.html") and f"offline-{build}" in get("/sw.js")
    for u in ("/../studio/store.py", "/%2e%2e/app.py", "/nothing"):
        try: get(u); raise SystemExit("served " + u)
        except urllib.error.HTTPError as e: assert e.code == 404
    # saving queries to a Trino table: look, create after showing the statement, set up once, then add
    def fails(name, body):
        try: api(name, body)
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
        raise SystemExit("should fail: " + name)
    did = lambda: json.loads(op.open(f"http://127.0.0.1:{MOCK}/seen").read())["did"]
    T = 'hive.me."mine"'
    look = api("table/look", {"table": T})
    assert look["columns"] is None and look["create"].startswith('CREATE TABLE "hive"."me"."mine" (\n  "saved_on" date,'), look
    assert fails("table/create", {"table": T, "sql": "DROP TABLE x"})[0] == 400 and not did()
    cols = api("table/create", {"table": T, "sql": look["create"]})["columns"]
    assert [c["guess"] for c in cols] == ["date", "title", "project", "requester", "notes", "sql"] and did() == [look["create"]], cols
    F = [{"name": c["name"], "from": c["guess"]} for c in cols]
    assert "gets the SQL" in fails("table/setup", {"table": T, "fields": F[:-1]})[1]["error"]
    api("table/setup", {"table": T, "fields": F})
    tricky = "select 'it''s' -- ünï ✓; drop table x\n  from t"
    one = api("saved/put", {"title": "O'Brien", "sql": tricky, "requester": "Sam"})["id"]; two = api("saved/put", {"title": "Two", "sql": "select 2"})["id"]
    assert api("table/push", {"ids": [one]})["added"] == 1
    day = time.strftime("%Y-%m-%d")
    want = ('INSERT INTO "hive"."me"."mine" ("saved_on", "title", "project", "requested_by", "notes", "query")\nVALUES\n'
            f"(DATE '{day}', 'O''Brien', NULL, 'Sam', NULL, 'select ''it''''s'' -- ünï ✓; drop table x\n  from t')")
    assert did()[-1] == want, did()[-1]
    e = fails("table/push", {"ids": [one]})[1]
    assert e["code"] == "again" and len(did()) == 2, e
    assert api("table/push", {"ids": [one, two]})["added"] == 1 and "'Two'" in did()[-1] and "Brien" not in did()[-1]  # only what is new, in one statement
    assert api("table/push", {"ids": [one], "again": True})["added"] == 1
    bad = api("saved/put", {"title": "x", "sql": "no space left"})["id"]
    e = fails("table/push", {"ids": [bad]})[1]
    assert "did not add it" in e["error"] and not [x for x in api("saved")["items"] if x["id"] == bad][0]["tabled"], e
    cols = api("table/look", {"table": "hive.me.narrow"})["columns"]
    assert [c["guess"] for c in cols] == ["", "sql", "date"], cols
    for t in ("me.mine", "hive.me.a b", "x", ""): assert fails("table/look", {"table": t})[0] == 400, t
    prof = {"id": api("state")["settings"]["activeProfile"], "url": f"http://127.0.0.1:{MOCK}", "user": "me", "auth": "none", "catalog": "hive"}
    api("profile/save", {"profile": {**prof, "readOnly": True}})
    assert "read only" in fails("table/push", {"ids": [two], "again": True})[1]["error"]
    api("profile/save", {"profile": prof})
    n = len(did())
    for i in (one, two, bad): api("saved/delete", {"id": i})
    assert len(did()) == n == 4, did()  # deleting here never touches the table
    # pivot of a finished result
    rid = api("run", {"tab": "t4", "cap": 0, "statements": [{"sql": "SELECT shop"}]})["runs"]
    while api("run/status", {"ids": rid})["runs"][0]["state"] in ("waiting", "running"):
        time.sleep(0.05)
    p = api("run/pivot", {"id": rid[0], "rows": [{"col": 0, "by": "quarter"}], "cols": [{"col": 2}], "values": [{"agg": "count"}, {"agg": "sum", "col": 4}]})
    assert len(p["rows"]) == 4 and p["cols"] == [["failed"], ["paid"], ["refunded"]] and p["grand"][0] == str(p["n"]) and not p["capped"], p
    # saved queries keep a project and notes; saving the SQL again leaves them alone
    i = api("saved/put", {"title": "T", "sql": "SELECT 1", "project": " Loans ", "notes": "n"})["id"]
    api("saved/put", {"id": i, "title": "T", "sql": "SELECT 2"})
    x = api("saved")["items"][0]
    assert (x["sql"], x["project"], x["notes"]) == ("SELECT 2", "Loans", "n"), x
    # clearing the catalog and schema goes back to the connection's own
    head = lambda: json.loads(op.open(f"http://127.0.0.1:{MOCK}/seen").read())
    for cat, sch, want in (("system", "runtime", ("system", "runtime")), ("", "", ("hive", None))):
        rid = api("run", {"tab": "t2", "statements": [{"sql": "SELECT 1"}], "catalog": cat, "schema": sch})["runs"][0]
        while api("run/status", {"ids": [rid]})["runs"][0]["state"] in ("waiting", "running"):
            time.sleep(0.05)
        assert (head().get("X-Trino-Catalog"), head().get("X-Trino-Schema")) == want, head()
    # a rejected login is tried once, not again by every lookup, or the account could lock
    api("profile/save", {"profile": {"url": f"http://127.0.0.1:{MOCK}", "user": "me", "auth": "jwt"}, "secret": "wrong"})
    for _ in range(3):
        assert run("SELECT 1")["error"]["login"]
    assert head()["rejected"] == 1, head()
    # Google / company sign-in: the page is told where to sign in, then the query carries on by itself
    api("profile/save", {"profile": {"url": f"http://127.0.0.1:{MOCK}", "user": "sso", "auth": "browser"}})
    seq = api("events", {"after": 0})["seq"]
    s = run("SELECT 1")
    assert s["state"] == "finished", s
    kinds = {e["kind"]: e["data"] for e in api("events", {"after": seq})["events"]}
    assert kinds["login"]["url"] == "https://login.invalid/start" and kinds["login_done"]["ok"], kinds
    assert b"good" not in Path(home, "studio.db").read_bytes() or sys.platform == "linux"  # the token is stored encrypted
    # password must never travel over plain http
    api("profile/save", {"profile": {"url": f"http://127.0.0.1:{MOCK}", "user": "me", "auth": "password"}, "secret": "x"})
    assert "https" in run("SELECT 1")["error"]["message"]
    msgs = "\n".join(json.dumps(m) for m in [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_tabs", "arguments": {}}}]) + "\n"
    out = subprocess.run([sys.executable, ROOT / "app.py", "--mcp"], input=msgs, capture_output=True, text=True, env=env).stdout.splitlines()
    assert len(json.loads(out[1])["result"]["tools"]) == 9 and not json.loads(out[2])["result"]["isError"]
    print("All checks passed")
finally:
    app.terminate(); mock.terminate(); app.wait(); mock.wait()
