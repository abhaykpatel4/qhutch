"""Start at sign-in, and Stop, on Windows, Mac and Linux. Uses its own entry and removes it.
Run: python tests/test_startup.py [path to the packaged app] [--net]     (--net also makes one real HTTPS call)"""
import json, os, plistlib, re, shlex, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
args = [a for a in sys.argv[1:] if a != "--net"]
EXE = [str(Path(args[0]).resolve())] if args else [sys.executable, str(ROOT / "app.py")]
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
home, KEY, PORT = tempfile.mkdtemp(), f"QHutch test {os.getpid()}", 20000 + os.getpid() % 20000
env = {**os.environ, "QHUTCH_HOME": home, "QHUTCH_STARTUP_NAME": KEY, "QHUTCH_NO_TRAY": "1"}
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
if WIN:
    import winreg
else:
    env["XDG_CONFIG_HOME"] = str(Path(home, "config with space"))
FILE = Path.home() / f"Library/LaunchAgents/local.{KEY.replace(' ', '-')}.plist" if MAC else Path(home, "config with space/autostart", KEY.replace(" ", "-") + ".desktop")


def entry():
    """What the system will run at sign-in, read the way the system reads it."""
    if not WIN:
        if not FILE.exists():
            return None
        if MAC:
            subprocess.run(["plutil", "-lint", str(FILE)], check=True, stdout=subprocess.DEVNULL)
            return plistlib.loads(FILE.read_bytes())["ProgramArguments"]
        line = next(x for x in FILE.read_text().splitlines() if x.startswith("Exec="))[5:]
        return shlex.split(line.replace("\\\\", "\\").replace("%%", "%"))
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            return winreg.QueryValueEx(k, KEY)[0]
    except OSError:
        return None


def elsewhere():
    if WIN:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, KEY, 0, winreg.REG_SZ, "/elsewhere --background")
    elif MAC:
        FILE.write_bytes(plistlib.dumps({"Label": "x", "RunAtLoad": True, "ProgramArguments": ["/elsewhere", "--background"]}))
    else:
        FILE.write_text("[Desktop Entry]\nType=Application\nExec=/elsewhere --background\n")


op = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def launch(cmd):
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        try:
            port = json.loads(Path(home, "server.json").read_text())["port"]
            return p, port, op.open(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
        except (OSError, ValueError):
            time.sleep(0.1)
    p.kill()
    raise SystemExit("did not start")


def run(cmd):
    p, port, page = launch(cmd)
    token = re.search(r'name="studio-token" content="([^"]+)"', page)
    def api(name, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{port}/api/{name}", json.dumps(body or {}).encode(),
                                   {"X-Studio-Token": token[1], "Content-Type": "application/json"})
        return json.loads(op.open(r, timeout=20).read() or "null")
    p.port = port
    return p, api


def stopped(p):
    """The server must be gone. The .exe's launcher may stay a little longer, deleting its unpacked files
    once antivirus lets go of them; the next start has to work regardless."""
    if len(EXE) > 1 or not WIN:
        p.wait(20)
    for _ in range(200):
        with socket.socket() as c:
            if not Path(home, "server.json").exists() and c.connect_ex(("127.0.0.1", p.port)):
                return
        time.sleep(0.1)
    raise SystemExit("still running after Stop")


try:
    p, api = run(EXE + ["--background", "--port", str(PORT)])
    s = api("state")
    assert s["os"] == ("windows" if WIN else "mac" if MAC else "linux")
    assert s["startup"] == {"on": False, "other": None} and entry() is None, s["startup"]
    assert api("startup", {"on": True})["on"], api("state")["startup"]
    assert entry().endswith("--background") if WIN else entry() == [*EXE, "--background"], entry()
    if "--net" in sys.argv:  # the packaged app must find this computer's certificates
        api("profile/save", {"profile": {"name": "n", "url": "https://github.com", "user": "x", "auth": "none"}})
        rid = api("run", {"tab": "t", "statements": [{"sql": "SELECT 1"}]})["runs"]
        for _ in range(150):
            r = api("run/status", {"ids": rid})["runs"][0]
            if r["state"] not in ("waiting", "running"):
                break
            time.sleep(0.2)
        msg = (r["error"] or {}).get("message", "")
        print("HTTPS call answered:", msg[:120])
        assert r["state"] == "failed" and msg and not re.search("certificate|Can't find|refused the conn|timed out", msg, re.I), r
    api("quit"); stopped(p)
    # what the system will do at sign-in: run the saved command as it stands
    p, api = run(entry())
    assert api("state")["startup"]["on"]
    r = api("startup", {"on": False})
    assert not r["on"] and entry() is None
    # an entry for a copy somewhere else is reported, not mistaken for this one
    elsewhere()
    assert api("state")["startup"] == {"on": False, "other": "/elsewhere --background"}, api("state")["startup"]
    api("startup", {"on": False})
    assert entry() is None
    if WIN:
        api("quit")
    else:  # signing out of the computer
        p.terminate()
    stopped(p)
    # tools for Claude: talks over stdin and stdout even without a console
    ask = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    m = subprocess.Popen(EXE + ["--mcp"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    m.stdin.write(ask); m.stdin.flush()
    out = m.stdout.readline()
    m.stdin.close()
    assert len(json.loads(out)["result"]["tools"]) > 3, out
    print("Start-up checks passed", "(packaged)" if len(EXE) == 1 else "")
finally:
    if WIN:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, KEY)
        except OSError:
            pass
    else:
        FILE.unlink(missing_ok=True)
