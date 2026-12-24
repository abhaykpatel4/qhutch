"""Start with Windows: one entry for the current user in the Run key. Off until switched on in Settings."""
import os, subprocess, sys

from .brand import NAME, ROOT

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # where Task Manager notes what it switched off
KEY = os.environ.get("QHUTCH_STARTUP_NAME") or NAME  # tests use their own entry
supported = sys.platform == "win32"


def command():
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([sys.executable, "--background"])
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")  # no console window
    return subprocess.list2cmdline([exe if os.path.exists(exe) else sys.executable, str(ROOT / "app.py"), "--background"])


def _read(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, KEY)[0]
    except OSError:
        return None


def status():
    """on: this copy starts with Windows. other: the command of another copy that does."""
    if not supported:
        return {"supported": False, "on": False, "other": None}
    cmd, note = _read(RUN), _read(APPROVED)
    active = bool(cmd) and not (note and note[0] & 1)
    return {"supported": True, "on": active and cmd == command(), "other": cmd if active and cmd != command() else None}


def set_on(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        if on:
            winreg.SetValueEx(k, KEY, 0, winreg.REG_SZ, command())
    for path in ([APPROVED] if on else [RUN, APPROVED]):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, KEY)
        except OSError:
            pass
    return status()
