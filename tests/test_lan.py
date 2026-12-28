"""Access from other devices: what gets in, and what must not. Run: python tests/test_lan.py [--real]
Without --real a second loopback address stands in for the network, so no firewall question appears."""
import http.client, json, os, re, sys, tempfile, threading, time
from pathlib import Path

home = os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import lan, server

assert [lan.private(x) for x in ("10.1.2.3", "172.16.0.1", "172.31.9.9", "192.168.1.5", "8.8.8.8", "172.32.0.1", "127.0.0.1", "100.64.0.1", "::1", "x")] == [True] * 4 + [False] * 6
if "--real" in sys.argv:
    IP = lan.addresses()[0]
else:
    IP = "127.0.0.2" if sys.platform != "darwin" else sys.exit("On a Mac this test needs --real")
    lan.addresses = lambda: [IP]
    lan.private = server.private = lambda ip: ip.startswith("127.")

srv = server.Server(("127.0.0.1", 0), server.Handler)
st = server.Handler.st = server.Studio()
st.port = srv.server_address[1]
st.lan = lan.Lan(st.store, st.port, lambda ip: server.Server((ip, st.port), server.Remote))
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(ip, method, path, body=None, host=None, **head):
    c = http.client.HTTPConnection(ip, st.port, timeout=10)
    c.request(method, path, body, {"Host": host or f"{ip}:{st.port}", **{k.replace("_", "-"): v for k, v in head.items()}})
    r = c.getresponse()
    out = r.status, r.read().decode("utf-8", "replace"), r.headers
    c.close()
    return out


def local(name, body=None):
    code, text, _ = ask("127.0.0.1", "POST", "/api/" + name, json.dumps(body or {}), X_Studio_Token=st.token)
    assert code == 200, text
    return json.loads(text)


def shut():
    for _ in range(50):
        try: ask(IP, "GET", "/")
        except OSError: return True
        time.sleep(0.1)


# off by default: nothing listens on the network
assert local("lan") == {"on": False, "urls": [], "errors": {}, "code": None, "devices": 0}
assert shut()
s = local("lan", {"on": True})
code = s["code"]
assert s["urls"][0] == f"http://{IP}:{st.port}" and re.fullmatch(r"[A-Z2-9]{5}-[A-Z2-9]{5}", code), s
if sys.platform == "win32":
    assert code.replace("-", "").encode() not in Path(home, "studio.db").read_bytes(), "the code is stored in clear"

# without the code: the sign-in page and nothing else, even with this computer's own page token
status, page, h = ask(IP, "GET", "/")
assert status == 200 and "Access code" in page and st.token not in page and code not in page
for path in ("/app.js", "/download?t=x", "/ping", "/oauth/google/callback?state=x&code=y"):
    assert ask(IP, "GET", path)[0] == 403, path
for name in ("state", "run", "lan", "quit"):
    assert ask(IP, "POST", "/api/" + name, "{}", X_Studio_Token=st.token)[0] == 403, name
    assert ask(IP, "POST", "/api/" + name, "{}", X_Studio_Token="", Cookie="qhutch=")[0] == 403, name
for host in ("evil.example.com", f"127.0.0.1:{st.port}", f"localhost:{st.port}", ""):
    assert ask(IP, "GET", "/", host=host or " ")[0] == 403, host
    assert ask(IP, "POST", "/login", "code=" + code, host=host or " ")[0] == 403, host
assert ask(IP, "POST", "/login", "code=" + "A" * 5000)[0] == 403

# the right code, typed loosely
status, _, h = ask(IP, "POST", "/login", "code=" + code.lower().replace("-", "+"))
cookie = h["Set-Cookie"]
assert status == 303 and "HttpOnly" in cookie and "SameSite=Strict" in cookie
cookie = cookie.split(";")[0]
status, page, _ = ask(IP, "GET", "/", Cookie=cookie)
token = re.search(r'studio-token" content="([^"]+)"', page)[1]
assert token != st.token and st.token not in page and ask(IP, "GET", "/app.js", Cookie=cookie)[0] == 200


def far(name, body=None, **k):
    status, text, _ = ask(IP, "POST", "/api/" + name, json.dumps(body or {}), **{"X_Studio_Token": token, "Cookie": cookie, **k})
    return status, json.loads(text)


assert far("state", X_Studio_Token="wrong")[0] == 403 and far("state", Cookie="")[0] == 403
assert ask("127.0.0.1", "POST", "/api/state", "{}", X_Studio_Token=token, Cookie=cookie)[0] == 403  # its token is no use on the main address

# what it sees and may change
local("profile/save", {"profile": {"name": "Main", "url": "https://trino.example.com", "user": "secret-user", "auth": "none", "caFile": "C:/private.pem"}})
local("settings", {"claudePath": "C:/real.exe", "googleClientId": "client-id-1", "sources": [{"id": "1", "name": "n", "type": "gsheet", "url": "https://sheet.example.com/abc"}]})
local("tabs", {"tabs": [{"id": "mine"}]})
status, d = far("state")
seen = json.dumps(d)
assert status == 200 and d["remote"] and d["tabs"] is None and d["settings"]["profiles"][0]["name"] == "Main"
for hidden in ("secret-user", "trino.example.com", "private.pem", "real.exe", "client-id-1", "sheet.example.com", "mine", st.token, code.replace("-", "")):
    assert hidden not in seen, hidden
assert far("tabs", {"tabs": [{"id": "theirs"}]})[0] == 200
assert local("state")["tabs"]["tabs"][0]["id"] == "mine" and far("state")[1]["tabs"]["tabs"][0]["id"] == "theirs"
far("settings", {"theme": "dark", "claudePath": "C:/evil.exe", "confirmDestructive": False, "sources": [], "rowCap": 0, "activeProfile": "x"})
now = local("state")["settings"]
assert now["theme"] == "dark" and now["claudePath"] == "C:/real.exe" and now["confirmDestructive"] and now["sources"] and now["rowCap"] == 1000 and now["activeProfile"] != "x"

# every call that exists is either on the list or refused
calls = {n[4:] for n in dir(server.Handler) if n.startswith("api_")}
assert lan.ALLOWED <= calls, lan.ALLOWED - calls
for name in calls - lan.ALLOWED:
    status, d = far(name.replace("_", "/"))
    assert status == 403 and "only possible on the computer" in d["error"], (name, status, d)
    assert far(name)[0] == 403, name
assert {"lan", "startup", "quit", "profile_save", "claude_send", "claude_signin", "google_start", "sheet_setup", "sheet_result", "import", "bridge", "ask_answer"} <= calls - lan.ALLOWED

# guessing is slowed down, also for the right code
st.lan.fails.clear()
got = [ask(IP, "POST", "/login", f"code=WRONG{i}")[0] for i in range(lan.TRIES + 1)]
assert got == [403] * lan.TRIES + [429] and ask(IP, "POST", "/login", "code=" + code)[0] == 429, got
st.lan.fails.clear()

# a new code signs devices out; switching off closes the address
assert far("state")[0] == 200
assert local("lan", {"newCode": True})["code"] != code and far("state")[0] == 403
assert ask(IP, "POST", "/login", "code=" + code)[0] == 403
local("lan", {"on": False})
assert shut() and local("state")["version"]
print("Network checks passed", "on a real address" if "--real" in sys.argv else "")
