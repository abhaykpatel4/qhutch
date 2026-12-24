"""Start with Windows and Stop. Uses its own registry entry and removes it. Run: python tests/test_startup.py [path to .exe]"""
import json, os, re, socket, subprocess, sys, tempfile, time, urllib.request, winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = [str(Path(sys.argv[1]).resolve())] if len(sys.argv) > 1 else [sys.executable, str(ROOT / "app.py")]
home, KEY, PORT = tempfile.mkdtemp(), f"QHutch test {os.getpid()}", 20000 + os.getpid() % 20000
env = {**os.environ, "QHUTCH_HOME": home, "QHUTCH_STARTUP_NAME": KEY}
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def entry():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            return winreg.QueryValueEx(k, KEY)[0]
    except OSError:
        return None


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
    token = re.search(r'name="token" content="([^"]+)"', page) or re.search(r'content="([\w-]{20,})"', page)
    def api(name, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{port}/api/{name}", json.dumps(body or {}).encode(),
                                   {"X-Studio-Token": token[1], "Content-Type": "application/json"})
        return json.loads(op.open(r, timeout=20).read() or "null")
    p.port = port
    return p, api


def stopped(p):
    """The server must be gone. The .exe's launcher may stay a little longer, deleting its unpacked files
    once antivirus lets go of them; the next start has to work regardless."""
    if len(EXE) > 1:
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
    assert s["startup"] == {"supported": True, "on": False, "other": None} and entry() is None, s["startup"]
    assert api("startup", {"on": True})["on"] and entry().endswith("--background"), entry()
    api("quit"); stopped(p)
    # what Windows will do at sign-in: run the saved command as it stands
    p, api = run(entry())
    assert api("state")["startup"]["on"]
    r = api("startup", {"on": False})
    assert not r["on"] and entry() is None
    # an entry for a copy somewhere else is reported, not mistaken for this one
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, KEY, 0, winreg.REG_SZ, "C:\\elsewhere.exe --background")
    assert api("state")["startup"] == {"supported": True, "on": False, "other": "C:\\elsewhere.exe --background"}
    api("startup", {"on": False}); api("quit"); stopped(p)
    # tools for Claude: talks over stdin and stdout even without a console
    ask = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    m = subprocess.Popen(EXE + ["--mcp"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    m.stdin.write(ask); m.stdin.flush()
    out = m.stdout.readline()
    m.stdin.close()
    assert len(json.loads(out)["result"]["tools"]) > 3, out
    print("Start-up checks passed", "(.exe)" if len(EXE) == 1 else "")
finally:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, KEY)
    except OSError:
        pass
