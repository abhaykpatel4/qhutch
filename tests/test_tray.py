"""Windows: the icon by the clock, and the Start menu and desktop icons. Shows a test icon for a few seconds.
Run: python tests/test_tray.py [path to the .exe]"""
import ctypes, json, os, re, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

if sys.platform != "win32":
    sys.exit("Windows only.")
ROOT = Path(__file__).resolve().parent.parent
home, KEY = tempfile.mkdtemp(), f"QHutch test {os.getpid()}"
os.environ.update(QHUTCH_HOME=home, QHUTCH_STARTUP_NAME=KEY)
os.environ.pop("QHUTCH_NO_TRAY", None)
sys.path.insert(0, str(ROOT))
from studio import tray

# the icon itself: click, menu choices, hover text that follows, and leaving
did, tip = [], ["one"]
t = tray.Tray(lambda: tip[0], lambda: [("Open", lambda: did.append("open")), None, ("Grey", None), ("A & B", lambda: did.append("b"))])
assert t.up.wait(5) and t.hwnd and t.icon, "no window or icon"
send = ctypes.WinDLL("user32").SendMessageW
send.argtypes = tray.user.PostMessageW.argtypes
for msg, wp, lp in ((tray.WM_APP, 1, tray.LEFT_UP), (tray.WM_COMMAND, 2, 0), (tray.WM_COMMAND, 3, 0), (tray.WM_COMMAND, 4, 0), (tray.WM_COMMAND, 99, 0)):
    send(t.hwnd, msg, wp, lp)
    time.sleep(0.2)
assert did == ["open", "b"], did
tip[0] = "two"
send(t.hwnd, tray.WM_TIMER, 1, 0)
assert t.last == "two"
print("Taskbar took the icon:", t.shown)
t.shown = False
send(t.hwnd, t.restarted, 0, 0)  # Explorer restarted
t.close()
assert not t.thread.is_alive()

# the whole app: finds its icon's window, quits from its menu, and leaves nothing behind
EXE = [str(Path(sys.argv[1]).resolve())] if len(sys.argv) > 1 else [sys.executable, str(ROOT / "app.py")]
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
p = subprocess.Popen(EXE + ["--background", "--port", str(20000 + os.getpid() % 20000)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(200):
    try:
        port = json.loads(Path(home, "server.json").read_text())["port"]
        page = op.open(f"http://127.0.0.1:{port}/").read().decode()
        break
    except (OSError, ValueError):
        time.sleep(0.1)
token = re.search(r'studio-token" content="([^"]+)"', page)[1]


def api(name, body=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/{name}", json.dumps(body or {}).encode(), {"X-Studio-Token": token, "Content-Type": "application/json"})
    return json.loads(op.open(r, timeout=20).read())


try:
    assert api("state")["shortcuts"] == {"startMenu": False, "desktop": False}
    for kind in ("startMenu", "desktop"):
        assert api("shortcut", {"kind": kind, "on": True})[kind] is True
    from studio import shortcuts  # same KEY, so the same files
    for kind in shortcuts.FOLDERS:
        raw = shortcuts.path(kind).read_bytes()
        has = lambda text: text.encode("utf-16-le").lower() in raw.lower() or text.encode("mbcs").lower() in raw.lower()
        assert raw[:4] == b"L\0\0\0" and not has("--background"), kind
        assert has(EXE[0]) if len(EXE) == 1 else has("app.py") and has("app.ico") and has("python"), kind
finally:
    for kind in ("startMenu", "desktop"):
        assert api("shortcut", {"kind": kind, "on": False})[kind] is False

find = ctypes.WinDLL("user32").FindWindowExW
find.restype, find.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
pid_of = ctypes.WinDLL("user32").GetWindowThreadProcessId
pid_of.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
listening = int(next(x.split()[-1] for x in subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout.splitlines() if f"127.0.0.1:{port} " in x and "LISTENING" in x))
hwnd, mine = None, None
while hwnd := find(None, hwnd, tray.CLASS, None):
    pid = ctypes.c_ulong()
    pid_of(hwnd, ctypes.byref(pid))
    if pid.value == listening:  # never touch an app the person has open
        mine = hwnd
assert mine, "the app has no icon"
send(mine, tray.WM_COMMAND, 6, 0)  # Open, line, Network is off, Network settings, line, Quit
for _ in range(100):
    if not Path(home, "server.json").exists():
        break
    time.sleep(0.1)
assert not Path(home, "server.json").exists(), "still running after Quit"
print("Tray and icon checks passed", "(packaged)" if len(EXE) == 1 else "")
