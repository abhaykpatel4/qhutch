"""Local storage: settings, history, saved queries, metadata cache and secrets.

Everything lives in ~/.qhutch (override with QHUTCH_HOME), never in the project folder.
"""
import base64, json, os, secrets, sqlite3, sys, threading, time
from pathlib import Path

from .brand import NAME, SLUG

_OLD = Path.home() / ".trino-studio"  # the app's first name; people who have it keep using it
HOME = Path(os.environ.get("QHUTCH_HOME") or (_OLD if (_OLD / "studio.db").exists() else Path.home() / f".{SLUG}"))
HOME.mkdir(parents=True, exist_ok=True)
(HOME / "results").mkdir(exist_ok=True)

HOUSE_STYLE = """- SELECT at column 0 with the first column on the same line; following columns at 7 spaces.
- FROM, JOIN and WHERE at 2 spaces. AND, GROUP BY and ORDER BY at 8 spaces.
- CASE at 7 spaces, WHEN lines aligned with the first WHEN, closing "end as name" at 8 spaces.
- Aggregates lowercase. No space before parentheses.
- No AS except in "end as". Never alias a column to its own name.
- GROUP BY uses positions (1, 2, 3).
- Use IN(...) to group values in one WHEN. Prefer LEFT JOIN ... IS NULL over NOT IN / NOT EXISTS.
- Dates as date'YYYY-MM-DD'; date maths as + interval '1' day.
- Always filter the partition column (often dt or ds)."""

DEFAULTS = {
    "profiles": [],
    "activeProfile": None,
    "theme": "light",
    "fontSize": 13,
    "rowCap": 1000,
    "copyMax": 10000,
    "ghostText": True,
    "lint": True,
    "partitionGuard": True,
    "partitionColumns": "dt, ds",
    "confirmDestructive": True,
    "notify": True,
    "favouriteSchemas": "",
    "houseStyle": HOUSE_STYLE,
    "ai": "claude",
    "aiModels": {},
    "aiUrls": {},
    "aiRows": {},
    "claudePath": "",
    "claudeModel": "",
    "claudeReadsRows": True,
    "googleClientId": "",
    "sources": [],
    "pushUrl": "",
    "pushTab": "",
    "sheetSetup": {},
    "tableSetup": {},
    "keys": {},
}


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(HOME / "studio.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ts REAL, sql TEXT, state TEXT,
              elapsed INTEGER, nrows INTEGER, bytes INTEGER, error TEXT, qid TEXT, profile TEXT);
            CREATE TABLE IF NOT EXISTS saved(id INTEGER PRIMARY KEY, ts REAL, title TEXT, sql TEXT);
            CREATE TABLE IF NOT EXISTS corpus(source TEXT, title TEXT, sql TEXT);
            CREATE TABLE IF NOT EXISTS meta(profile TEXT, k TEXT, v TEXT, ts REAL, PRIMARY KEY(profile, k));
            CREATE INDEX IF NOT EXISTS ix_hist ON history(ts);
            """)
            have = {r["name"] for r in self.db.execute("PRAGMA table_info(saved)")}
            for c in ("project", "notes", "pushed", "requester", "tabled"):
                if c not in have:
                    self.db.execute(f"ALTER TABLE saved ADD COLUMN {c} TEXT")

    # --- key/value
        if not self.get("rowCap1000"):  # the default went from 10,000 to 1,000 in 0.3.0; it was stored even when never chosen
            old = self.get("settings") or {}
            if old.get("rowCap") == 10000:
                self.put("settings", {**old, "rowCap": 1000})
            self.put("rowCap1000", True)

    def get(self, k, default=None):
        with self.lock:
            r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, json.dumps(v)))

    def settings(self):
        return {**DEFAULTS, **(self.get("settings") or {})}

    def save_settings(self, patch):
        with self.lock:
            s = self.settings()
            s.update({k: v for k, v in patch.items() if k in DEFAULTS})
            self.put("settings", s)
        return s

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    def replace_corpus(self, source, items):
        with self.lock, self.db:
            self.db.execute("DELETE FROM corpus WHERE source=?", (source,))
            self.db.executemany("INSERT INTO corpus VALUES(?,?,?)",
                                [(source, t, s) for t, s in items])

    # --- metadata cache
    def meta_get(self, profile, k, max_age=7 * 86400):
        with self.lock:
            r = self.db.execute("SELECT v, ts FROM meta WHERE profile=? AND k=?", (profile, k)).fetchone()
        if r and time.time() - r[1] < max_age:
            return json.loads(r[0])
        return None

    def meta_put(self, profile, k, v):
        self.x("INSERT OR REPLACE INTO meta VALUES(?,?,?,?)", (profile, k, json.dumps(v), time.time()))

    # --- secrets
    def secret_set(self, name, value):
        with self.lock:
            s = self.get("secrets") or {}
            if value:
                s[name] = protect(value)
            else:
                s.pop(name, None)
            self.put("secrets", s)

    def upgrade_secrets(self):
        """Mac: encrypt what earlier versions kept unencrypted."""
        with self.lock:
            s = self.get("secrets") or {}
            old = [k for k, v in s.items() if v.startswith("plain:")]
            if sys.platform == "darwin" and old:
                self.put("secrets", {**s, **{k: protect(unprotect(s[k])) for k in old}})

    def secret_get(self, name):
        v = (self.get("secrets") or {}).get(name)
        try:
            return unprotect(v) if v else None
        except Exception:
            return None  # e.g. the file was copied from another account

    def api_token(self):
        t = self.get("api_token")
        if not t:
            t = secrets.token_urlsafe(32)
            self.put("api_token", t)
        return t


def _dpapi(data, decrypt):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    c = ctypes.windll.crypt32
    fn = c.CryptUnprotectData if decrypt else c.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):
        raise OSError("Windows could not protect the secret")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.p, ctypes.c_void_p))


def _keychain(create):
    from . import keychain
    return keychain, keychain.key(NAME, str(HOME), create)


def protect(s):
    """Windows: encrypted for this Windows user (DPAPI). Mac: with a key in the Keychain. Linux: file permissions only."""
    if sys.platform == "win32":
        return "dpapi:" + base64.b64encode(_dpapi(s.encode(), False)).decode()
    if sys.platform == "darwin":
        try:
            m, k = _keychain(True)
            return "mac:" + base64.b64encode(m.seal(k, s.encode())).decode()
        except OSError:  # no Keychain, or the person refused: kept as on Linux, and Settings says so
            pass
    return "plain:" + base64.b64encode(s.encode()).decode()


def unprotect(s):
    kind, _, body = s.partition(":")
    raw = base64.b64decode(body)
    if kind == "mac":
        m, k = _keychain(False)
        return m.unseal(k, raw).decode()
    return (_dpapi(raw, True) if kind == "dpapi" else raw).decode()


def protection():
    """How the next secret would be kept: "windows", "keychain" or "file"."""
    if sys.platform == "win32":
        return "windows"
    return "keychain" if sys.platform == "darwin" and protect("x").startswith("mac:") else "file"


if sys.platform != "win32":
    os.chmod(HOME, 0o700)
