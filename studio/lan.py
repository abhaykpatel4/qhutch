"""Optional access from other devices on the same private network. Off until switched on in Settings.

The app itself always listens on 127.0.0.1 only. When this is on, a second listener opens on each private address
of this computer (10.x, 172.16-31.x, 192.168.x). A device must enter the access code first, and then can use only
the calls in ALLOWED: no connections, passwords, sign-ins, Claude, file paths, network or start-up settings.
"""
import ipaddress, secrets, socket, threading, time
from collections import deque

from .system import OS

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no look-alikes
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
ALLOWED = {"state", "tabs", "settings", "run", "run_status", "run_rows", "run_profile", "run_pivot", "run_cancel", "run_export", "meta", "suggest_tables",
           "suggest_context", "suggest_inline", "format", "base_search", "history", "saved", "saved_put", "saved_delete", "sheet_push", "table_push", "events"}
SETTINGS = {"theme", "fontSize", "ghostText", "lint", "notify"}  # what another device may change
DAYS, TRIES, PAUSE = 7, 8, 60


def private(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and any(a in n for n in PRIVATE)


def addresses():
    """Private addresses of this computer, the one in everyday use first. Nothing is sent."""
    out = []
    for target in ("8.8.8.8", "192.168.255.254", "10.255.255.254", "172.31.255.254"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((target, 9))
                out.append(s.getsockname()[0])
            except OSError:
                pass
    if OS == "windows":  # quick here; elsewhere it can wait on the network
        try:
            out += socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            pass
    return [ip for ip in dict.fromkeys(out) if private(ip)]


class Lan:
    def __init__(self, store, port, listen):
        """listen(address) opens a listener and returns it, or raises OSError."""
        self.store, self.port, self.listen = store, port, listen
        self.lock, self.open, self.errors = threading.RLock(), {}, {}
        self.sessions, self.fails = {}, deque(maxlen=TRIES)
        self.wake = threading.Event()
        self.refresh()
        threading.Thread(target=self.watch, daemon=True).start()

    # --- switching on and off
    def on(self):
        return bool(self.store.get("lan"))

    def set_on(self, on):
        self.store.put("lan", bool(on))
        if not on:
            self.sessions.clear()
        self.refresh()
        self.wake.set()

    def refresh(self):
        """Addresses change with Wi-Fi and VPN, so listeners follow them."""
        with self.lock:
            want = addresses() if self.on() else []
            for ip in [x for x in self.open if x not in want]:
                srv = self.open.pop(ip)
                threading.Thread(target=lambda s=srv: (s.shutdown(), s.server_close()), daemon=True).start()
            self.errors = {}
            for ip in want:
                if ip not in self.open:
                    try:
                        srv = self.listen(ip)
                    except OSError as e:
                        self.errors[ip] = str(e)
                        continue
                    self.open[ip] = srv
                    threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.order = [ip for ip in want if ip in self.open]

    def watch(self):
        while True:
            self.wake.wait(15 if self.on() else None)
            self.wake.clear()
            if self.on():
                self.refresh()

    # --- who may in
    def code(self, new=False):
        c = self.store.secret_get("lan:code")
        if new or not c:
            c = "".join(secrets.choice(ALPHABET) for _ in range(10))
            self.store.secret_set("lan:code", c)
            self.sessions.clear()
        return c

    def sign_in(self, typed):
        """A new session, or None when the code is wrong. Raises when there were too many wrong ones."""
        with self.lock:
            now = time.time()
            if len(self.fails) == TRIES and now - self.fails[0] < PAUSE:
                raise PermissionError("Too many wrong codes. Wait a minute and try again.")
            if not secrets.compare_digest("".join(typed.upper().split()).replace("-", "").encode(), self.code().encode()):
                self.fails.append(now)
                return None
            sid = secrets.token_urlsafe(32)
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            self.sessions[sid] = (secrets.token_urlsafe(32), now + DAYS * 86400)
            return sid

    def token(self, sid):
        """The page token of a live session, or None."""
        s = self.sessions.get(sid or "")
        return s[0] if s and s[1] > time.time() else None

    def status(self, new_code=False):
        on = self.on()
        code = self.code(new_code) if on else None
        return {"on": on, "urls": [f"http://{ip}:{self.port}" for ip in self.order] if on else [], "errors": self.errors if on else {},
                "code": f"{code[:5]}-{code[5:]}" if code else None, "devices": len([1 for _, end in self.sessions.values() if end > time.time()])}
