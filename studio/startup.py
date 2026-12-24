"""Start at sign-in, for the current user only. Off until switched on in Settings.

Windows: an entry in the Run key. Mac: a file in ~/Library/LaunchAgents. Linux: a file in ~/.config/autostart.
"""
import os, plistlib, shlex, subprocess, sys
from pathlib import Path

from .brand import NAME, ROOT, SLUG
from .system import FROZEN, OS

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # where Task Manager notes what it switched off
KEY = os.environ.get("QHUTCH_STARTUP_NAME") or NAME  # tests use their own entry


def command():
    if FROZEN:
        return [sys.executable, "--background"]
    exe = sys.executable
    if OS == "windows":  # no console window
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        exe = w if os.path.exists(w) else exe
    return [exe, str(ROOT / "app.py"), "--background"]


def _file():
    name = SLUG if KEY == NAME else KEY.replace(" ", "-")
    if OS == "mac":
        return Path.home() / f"Library/LaunchAgents/local.{name}.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / f"autostart/{name}.desktop"


def _exec(args):
    """Quoted as the desktop entry standard asks."""
    def q(a):
        for c in '\\"`$':
            a = a.replace(c, "\\" + c)
        return '"' + a.replace("\\", "\\\\").replace("%", "%%") + '"'
    return " ".join(map(q, args))


def _read(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, KEY)[0]
    except OSError:
        return None


def _saved():
    """(command that starts at sign-in or None, what this copy would save)"""
    if OS == "windows":
        cmd, note = _read(RUN), _read(APPROVED)
        return (None if note and note[0] & 1 else cmd), subprocess.list2cmdline(command())
    try:
        raw = _file().read_bytes()
    except OSError:
        raw = None
    if OS == "mac":
        try:
            d = plistlib.loads(raw) if raw else {}
        except Exception:
            d = {}
        args = d.get("ProgramArguments")
        return (shlex.join(args) if args and d.get("RunAtLoad") and not d.get("Disabled") else None), shlex.join(command())
    d = dict(line.split("=", 1) for line in (raw or b"").decode("utf-8", "replace").splitlines() if "=" in line)
    off = d.get("Hidden") == "true" or d.get("X-GNOME-Autostart-enabled") == "false"
    return (None if off else d.get("Exec")), _exec(command())


def status():
    """on: this copy starts at sign-in. other: the command of another copy that does."""
    cmd, mine = _saved()
    return {"on": cmd == mine, "other": cmd if cmd and cmd != mine else None}


def set_on(on):
    if OS == "windows":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            if on:
                winreg.SetValueEx(k, KEY, 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
        for path in ([APPROVED] if on else [RUN, APPROVED]):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, KEY)
            except OSError:
                pass
        return status()
    f = _file()
    if not on:
        f.unlink(missing_ok=True)
        return status()
    if "/AppTranslocation/" in sys.executable:
        raise OSError(f"Move {NAME} to your Applications folder and open it from there first.")
    f.parent.mkdir(parents=True, exist_ok=True)
    if OS == "mac":
        f.write_bytes(plistlib.dumps({"Label": f.stem, "ProgramArguments": command(), "RunAtLoad": True, "ProcessType": "Interactive"}))
    else:
        f.write_text(f"[Desktop Entry]\nType=Application\nName={NAME}\nExec={_exec(command())}\nTerminal=false\n", encoding="utf-8")
    return status()
