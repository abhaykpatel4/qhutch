"""Opens the packaged Mac app the way Finder does. For GitHub's Macs: it uses the real data folder.
Run: python tests/check_mac_app.py dist/QHutch.app"""
import json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path

if not os.environ.get("CI"):
    sys.exit("Only for GitHub's test Macs.")
app, home = str(Path(sys.argv[1]).resolve()), Path.home() / ".qhutch"
log = lambda: (home / "app.log").read_text() if (home / "app.log").exists() else ""


def until(f, what):
    for _ in range(300):
        try:
            v = f()
            if v:
                return v
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise SystemExit(f"Timed out: {what}\n{log()}")


subprocess.run(["open", app], check=True)
port = until(lambda: json.loads((home / "server.json").read_text())["port"], "first open")
page = until(lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode(), "page")
time.sleep(3)
subprocess.run(["open", app], check=True)  # opening it again must bring the page back
until(lambda: "was opened again" in log(), "second open")
token = re.search(r'studio-token" content="([^"]+)"', page)[1]
def api(name, body=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/{name}", json.dumps(body or {}).encode(), {"X-Studio-Token": token, "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())


state = api("state")
assert state["secrets"] == "keychain", state["secrets"]
api("profile/save", {"profile": {"name": "k", "url": "https://trino.example.com", "user": "u", "auth": "password"}, "secret": "hush-hush"})
assert b"hush-hush" not in (home / "studio.db").read_bytes()
urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", b"{}", {"X-Studio-Token": token, "Content-Type": "application/json"}))
until(lambda: not (home / "server.json").exists(), "stop")
time.sleep(1)
subprocess.run(["open", app], check=True)  # and it starts again after Stop
port = until(lambda: json.loads((home / "server.json").read_text())["port"], "third open")
until(lambda: api("state"), "page after restart")
assert api("state")["settings"]["profiles"][0]["hasSecret"], "the password can't be read after a restart"
subprocess.run(["pkill", "-TERM", "-f", "QHutch.app/Contents/MacOS"], check=True)
until(lambda: not (home / "server.json").exists(), "sign out")
assert "Traceback" not in log(), log()
print("Mac app checks passed")
