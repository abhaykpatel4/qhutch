"""Local web server. Listens on this computer only."""
import hashlib, html, json, mimetypes, os, re, secrets, signal, socketserver, sys, threading, time, traceback, urllib.request, uuid, webbrowser
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from datetime import datetime

from . import ai, claude, export, gsheet, push, sheets, shortcuts, startup, table
from .pivot import PivotError, pivot
from .lan import ALLOWED, SETTINGS, Lan, private
from .brand import EMAIL, NAME, REPO, ROOT, SLUG, TAGLINE, VERSION
from .system import FROZEN, OS
from .formatter import format_sql
from .store import HOME, Store, protection
from .suggest import Engine
from .trino import Client, LoginNeeded, Run, TrinoError

KEEP_RUNS = 60


class UserError(Exception):
    pass


class Studio:
    def __init__(self):
        self.store = Store()
        self.token = self.store.api_token()
        self.engine = Engine()
        self.google = sheets.Google(self.store)
        self.ai_signin = ai.SignIn(self.store)
        self.clients, self.sessions = {}, {}
        self.runs, self.chats, self.tickets = OrderedDict(), {}, {}
        self.events, self.eseq, self.ecv = deque(maxlen=300), int(time.time() * 1000), threading.Condition()
        self.meta_gate = threading.Semaphore(2)  # don't take up the cluster's queue with lookups
        self.meta_locks = {}
        self.asks = {}  # runs Claude wants to start
        self.lock = threading.RLock()
        self.port = None
        self.lan, self.push_lock = None, threading.Lock()
        for f in (HOME / "results").glob("*.jsonl"):
            try:
                f.unlink()
            except OSError:
                pass
        threading.Thread(target=self.rebuild, daemon=True).start()
        threading.Thread(target=self.sync_stale, daemon=True).start()

    # --- events to the page
    def emit(self, kind, data):
        with self.ecv:
            self.eseq += 1
            self.events.append((self.eseq, kind, data))
            self.ecv.notify_all()

    def wait_events(self, after, timeout=20):
        with self.ecv:
            if after <= 0:
                return {"seq": self.eseq, "events": []}
            self.ecv.wait_for(lambda: self.eseq > after, timeout)
            return {"seq": self.eseq, "events": [{"kind": k, "data": d} for s, k, d in self.events if s > after]}

    # --- connections
    def profile(self, pid=None):
        s = self.store.settings()
        pid = pid or s["activeProfile"]
        for p in s["profiles"]:
            if p["id"] == pid:
                return p
        raise UserError("Add a Trino connection in Settings first.")

    def client(self, pid=None):
        p = self.profile(pid)
        with self.lock:
            c = self.clients.get(p["id"])
            if not c or c.p != p:
                try:
                    c = self.clients[p["id"]] = Client(p, self.store, self.emit)
                except (OSError, ValueError) as e:
                    raise UserError(f"Couldn't load the CA file: {e}")
            return c

    def drop_client(self, pid):
        with self.lock:
            self.clients.pop(pid, None)

    # --- queries
    def start_runs(self, b):
        prof = self.profile(b.get("profile"))
        client = self.client(prof["id"])
        cap = b.get("cap")
        cap = self.store.settings()["rowCap"] if cap is None else int(cap)
        tab = b["tab"]
        stmts = [s for s in b["statements"] if s["sql"].strip()]
        if not stmts:
            raise UserError("There's nothing to run here.")
        if prof.get("readOnly"):
            for s in stmts:
                if not is_read(s["sql"]):
                    raise UserError(f"{prof['name']} is set to read only. Change that in Settings, Connections to run this.")
        runs = [Run(s["sql"], tab, prof["id"], cap, s.get("offset", 0)) for s in stmts]
        with self.lock:
            for r in runs:
                self.runs[r.id] = r
            for old in [r for r in self.runs.values() if r.ended][: max(0, len(self.runs) - KEEP_RUNS)]:
                old.dispose()
                self.runs.pop(old.id, None)
        session = self.sessions.setdefault((prof["id"], tab), {})
        for k in ("catalog", "schema"):
            if k in b:  # empty means back to the connection's default
                if session.get(k) != b[k] and k == "catalog":
                    session["schema"] = None
                session[k] = b[k]

        def work():
            for i, r in enumerate(runs):
                r.execute(client, session)
                self.record(r)
                self.emit("run_done", {"id": r.id, "tab": tab, "state": r.state, "nrows": r.nrows, "elapsed": r.elapsed_ms,
                                       "session": {k: session.get(k) for k in ("catalog", "schema")}})
                if r.state != "finished":
                    for x in runs[i + 1:]:
                        x.state = "skipped"
                        x.ended = time.time()
                    break
            threading.Thread(target=self.rebuild, daemon=True).start()

        threading.Thread(target=work, daemon=True).start()
        return [r.id for r in runs]

    def record(self, r):
        self.store.x("INSERT INTO history(ts,sql,state,elapsed,nrows,bytes,error,qid,profile) VALUES(?,?,?,?,?,?,?,?,?)",
                     (r.started or time.time(), r.sql, r.state, r.elapsed_ms, r.nrows, r.stats.get("processedBytes"),
                      (r.error or {}).get("message"), r.qid, r.profile))

    def run(self, rid):
        r = self.runs.get(rid)
        if not r:
            raise UserError("That result is no longer kept. Run the query again.")
        return r

    # --- metadata
    def lookup(self, kind, arg="", refresh=False, interactive=False):
        c = self.client()
        pid, key = c.p["id"], f"{kind}:{arg.lower()}"
        if not refresh:
            v = self.store.meta_get(pid, key)
            if v is not None:
                return v
        with self.lock:
            lk = self.meta_locks.setdefault((pid, key), threading.Lock())
        with lk:
            v = None if refresh else self.store.meta_get(pid, key)
            if v is not None:
                return v
            with self.meta_gate:
                v = self._lookup(c, kind, arg, interactive)
            self.store.meta_put(pid, key, v)
            return v

    def _lookup(self, c, kind, arg, interactive):
        if kind == "catalogs":
            return [r[0] for r in c.rows("SHOW CATALOGS", interactive)[1]]
        if kind == "functions":
            out = {}
            for name, ret, args, ftype, _det, desc in c.rows("SHOW FUNCTIONS", interactive)[1]:
                f = out.setdefault(name, {"name": name, "type": ftype, "desc": desc or "", "sigs": []})
                if len(f["sigs"]) < 6:
                    f["sigs"].append([args, ret])
            return list(out.values())
        parts = [p.strip('"') for p in arg.split(".")]
        q = ".".join('"' + p.replace('"', '""') + '"' for p in parts)
        if kind == "schemas":
            return [r[0] for r in c.rows(f"SHOW SCHEMAS FROM {q}", interactive)[1]]
        if kind == "tables":
            return [r[0] for r in c.rows(f"SHOW TABLES FROM {q}", interactive)[1]]
        if kind == "columns":
            return [{"name": r[0], "type": r[1], "part": "partition" in (r[2] or ""), "comment": r[3] or ""}
                    for r in c.rows(f"DESCRIBE {q}", interactive)[1]]
        raise UserError("Unknown lookup")

    def full_name(self, name):
        """Add the default catalog and schema, or the catalog this table is normally used with."""
        parts = name.split(".")
        p = self.profile()
        if len(parts) == 2 and p.get("catalog"):
            return p["catalog"] + "." + name
        if len(parts) == 1 and p.get("catalog") and p.get("schema"):
            return f"{p['catalog']}.{p['schema']}.{name}"
        return name

    def cached_tables(self):
        """Every table name already looked up, for schema-less completion."""
        try:
            pid = self.profile()["id"]
        except UserError:
            return []
        out = []
        for r in self.store.q("SELECT k, v FROM meta WHERE profile=? AND k LIKE 'tables:%'", (pid,)):
            sch = r["k"][7:]
            out += [f"{sch}.{t}" for t in json.loads(r["v"])]
        return out[:40000]

    def prefetch(self):
        for sch in re.split(r"[\n,]+", self.store.settings()["favouriteSchemas"]):
            if sch.strip():
                try:
                    self.lookup("tables", self.full_name(sch.strip()) if "." in sch else f"{self.profile().get('catalog')}.{sch.strip()}")
                except (TrinoError, UserError):
                    return

    # --- query base
    def rebuild(self):
        with self.lock:
            docs = [{"title": r["title"], "sql": r["sql"], "source": r["source"]} for r in self.store.q("SELECT * FROM corpus")]
            docs += [{"title": "", "sql": r["sql"], "source": "history"} for r in
                     self.store.q("SELECT sql FROM (SELECT id, sql FROM history WHERE state='finished' ORDER BY id DESC LIMIT 2000) ORDER BY id")]
            docs += [{"title": r["title"], "sql": r["sql"], "source": "saved"} for r in self.store.q("SELECT * FROM saved ORDER BY id")]
            self.engine.build(docs)

    def sync(self, sid):
        srcs = self.store.settings()["sources"]
        src = next((s for s in srcs if s["id"] == sid), None)
        if not src:
            raise UserError("That source was removed.")
        patch = {}
        if src["type"] == "gsheet":
            try:
                items = sheets.sync(src, self.google)
                self.store.replace_corpus(sid, items)
                patch = {"count": len(items), "synced": time.time(), "error": None if items else "No SQL found. Set the column that holds your queries."}
            except Exception as e:
                patch = {"error": str(e) if isinstance(e, sheets.SourceError) else f"Sync failed: {e}"}
        with self.lock:
            srcs = self.store.settings()["sources"]
            for s in srcs:
                if s["id"] == sid:
                    s.update(patch)
            self.store.save_settings({"sources": srcs})
        self.rebuild()
        return patch

    def sync_stale(self):
        for s in self.store.settings()["sources"]:
            if s["type"] == "gsheet" and s.get("enabled", True) and time.time() - (s.get("synced") or 0) > 6 * 3600:
                self.sync(s["id"])

    def add_source(self, name, items, kind="file"):
        with self.lock:
            srcs = self.store.settings()["sources"]
            src = next((s for s in srcs if s["name"] == name and s["type"] != "gsheet"), None)
            if not src:
                src = {"id": uuid.uuid4().hex[:8], "name": name, "type": kind}
                srcs.append(src)
            src.update(count=len(items), synced=time.time(), error=None)
            self.store.replace_corpus(src["id"], items)
            self.store.save_settings({"sources": srcs})
        self.rebuild()
        return src

    # --- tools for Claude
    def bridge(self, tool, a, rows=None, who="Claude"):
        """rows: whether this AI may see result rows; None for Claude Code and Claude Desktop, which follow Claude's setting."""
        st = self.store.get("tabs") or {"tabs": [], "active": None}
        if tool == "list_tabs":
            return {"tabs": [{"id": t["id"], "title": t["title"], "active": t["id"] == st["active"], "sql": t["sql"]} for t in st["tabs"]]}
        if tool == "propose_edit":
            tab = a.get("tab") or st["active"]
            if tab not in [t["id"] for t in st["tabs"]]:
                raise UserError("No such tab. Call list_tabs.")
            self.emit("propose", {"tab": tab, "sql": a["sql"], "note": a.get("note", "")})
            return {"status": "Shown to the user as a diff. They will accept or reject it in the app."}
        if tool == "open_tab":
            self.emit("open_tab", {"sql": a["sql"], "title": a.get("title") or f"From {who}", "who": who})
            return {"status": "Opened."}
        if tool == "run_query":
            aid = "ask_" + uuid.uuid4().hex[:8]
            self.asks[aid] = {"sql": a["sql"], "state": "waiting", "event": threading.Event()}
            self.emit("ask_run", {"id": aid, "sql": a["sql"], "title": a.get("title") or f"From {who}", "who": who})
            self.asks[aid]["event"].wait(50)
            return self.ask_status(aid)
        if tool == "get_run":
            rid = a["run"]
            if rid in self.asks:
                x = self.ask_status(rid)
                if x.get("run") is None:
                    return x
                rid = x["run"]
            r = self.run(rid)
            for _ in range(80):
                if r.ended:
                    break
                time.sleep(0.5)
            s = r.summary()
            out = {k: s[k] for k in ("id", "state", "error", "columns", "nrows", "capped", "elapsed", "stats")}
            if self.store.settings()["claudeReadsRows"] if rows is None else rows:
                out["rows"] = r.page(0, 50)["rows"]
            else:
                out["note"] = "Rows are hidden. The user can allow them in Settings, AI & MCP."
            return out
        if tool == "describe_table":
            name = self.full_name(a["table"])
            ctx = self.engine.context([{"name": name, "alias": None}])
            return {"table": name, "columns": self.lookup("columns", name), "often_used": ctx["columns"].get(name, {}),
                    "usual_filters": [f["text"] for f in ctx["filters"]], "usually_joined_with": self.engine.partners([name])}
        if tool == "list_tables":
            sch = a["schema"] if "." in a["schema"] else f"{self.profile().get('catalog')}.{a['schema']}"
            t = [x for x in self.lookup("tables", sch) if (a.get("contains") or "").lower() in x.lower()]
            return {"schema": sch, "tables": t[:500], "total": len(t)}
        if tool == "search_query_base":
            return {"queries": self.engine.search(a["text"], 10)}
        if tool == "add_to_query_base":
            items = [(str(q["title"])[:120], str(q["sql"])) for q in a["queries"]]
            s = self.add_source(str(a["source"])[:80], items, "claude")
            self.emit("sources", {})
            return {"status": f"Saved {len(items)} queries to {s['name']}."}
        raise UserError("Unknown tool")

    def ask_status(self, aid):
        x = self.asks[aid]
        if x["state"] == "waiting":
            return {"run": None, "id": aid, "status": f"Waiting for the user to approve. Call get_run with {aid} to check again."}
        if x["state"] == "rejected":
            return {"run": None, "status": "The user chose not to run this."}
        return {"run": x["run"], "status": "Approved and started. Call get_run for progress."}


def is_read(sql):
    s = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().lstrip("(").lower()
    if re.match(r"explain\s+analyze\b", s) or re.match(r"explain\s*\([^)]*\)\s*analyze", s):
        return bool(re.search(r"analyze\s+(verbose\s+)?(select|with|\()", s))
    return bool(re.match(r"(select|with|show|describe|desc|explain|values|table|use|set\s+session|reset\s+session)\b", s))


def public_settings(st):
    s = st.store.settings()
    s["profiles"] = [{**p, "hasSecret": bool(st.store.secret_get("pw:" + p["id"])),
                      "signedIn": bool(st.store.secret_get("tok:" + p["id"]))} for p in s["profiles"]]
    s["aiList"] = ai.public(st.store)
    s["googleCanWrite"] = st.google.can_write()
    s["googleSignedIn"], s["hasGoogleSecret"] = st.google.signed_in(), bool(st.store.secret_get("google:secret"))
    return s


def remote_settings(st):
    """What another device gets to see: enough to work, nothing about accounts, links or paths."""
    s = public_settings(st)
    keep = SETTINGS | {"activeProfile", "rowCap", "copyMax", "partitionGuard", "partitionColumns", "confirmDestructive", "favouriteSchemas", "keys", "googleCanWrite", "googleSignedIn"}
    return {**{k: v for k, v in s.items() if k in keep}, "sources": [], "claudeReadsRows": False,
            "profiles": [{k: p.get(k) for k in ("id", "name", "catalog", "schema", "readOnly", "color")} for p in s["profiles"]],
            "sheetSetup": {k: s["sheetSetup"][k] for k in ("tab",) if k in s["sheetSetup"]},
            "tableSetup": {k: s["tableSetup"][k] for k in ("table",) if k in s["tableSetup"]}}


class Web:
    """The page's files, read once at start. A server that keeps running while its folder is updated then still
    hands out the page it was made for. QHUTCH_DEV=1 reads them again on every request."""

    def __init__(self):
        self.kept = self.build = None

    @property
    def files(self):
        if self.kept is None or os.environ.get("QHUTCH_DEV"):
            base = ROOT / "web"
            d = {"/" + f.relative_to(base).as_posix(): f.read_bytes() for f in sorted(base.rglob("*")) if f.is_file()}
            self.build = hashlib.sha256(VERSION.encode() + b"".join(k.encode() + v for k, v in d.items() if not k.startswith("/vendor/"))).hexdigest()[:12]
            for k in ("/offline.html", "/sw.js"):
                d[k] = d[k].replace(b"__NAME__", html.escape(NAME).encode()).replace(b"__BUILD__", self.build.encode())
            self.kept = d
        return self.kept


WEB = Web()


class SheetAccess(UserError):
    code = "access"


class SheetSignIn(UserError):
    code = "signin"


class AlreadyAdded(UserError):
    code = "again"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    st: Studio = None
    remote = False  # True for other devices on the network, see Remote below

    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype="application/json", extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {"Cache-Control": "no-store"}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        # Stops other websites from reaching this server through a renamed host.
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.st.port}", f"localhost:{self.st.port}")

    def page_token(self):
        return self.st.token

    def refuse(self, code, error):
        """Read what was sent, up to a limit, so that the browser gets the answer and not a broken connection."""
        self.close_connection = True
        try:
            self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 1 << 16)))
        except (OSError, ValueError):
            pass
        self.reply(code, {"error": error})

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self.host_ok():
            return self.reply(403, {"error": "Wrong host"})
        try:
            if u.path == "/":
                page = WEB.files["/index.html"].decode().replace("__TOKEN__", self.page_token()).replace("__NAME__", html.escape(NAME)).replace("__TAGLINE__", html.escape(TAGLINE))
                return self.reply(200, page.encode(), "text/html; charset=utf-8", {
                    "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                               "font-src 'self' data:; worker-src 'self' blob:; frame-ancestors 'none'"})
            if u.path == "/ping":
                return self.reply(200, {"app": SLUG})
            if u.path == "/oauth/google/callback":
                try:
                    if q.get("error"):
                        raise sheets.SourceError("Google sign-in was cancelled.")
                    self.st.google.finish(q.get("state"), q.get("code"))
                    msg = "Signed in. You can close this tab and go back to " + NAME + "."
                    self.st.emit("google", {"ok": True})
                except Exception as e:
                    msg = str(e)
                    self.st.emit("google", {"ok": False, "error": msg})
                return self.reply(200, f"<!doctype html><meta charset=utf-8><title>{NAME}</title><p style='font:16px system-ui;margin:3em'>{html.escape(msg)}".encode(), "text/html; charset=utf-8")
            if u.path == "/oauth/openrouter/callback":
                try:
                    self.st.ai_signin.finish(q.get("state"), q.get("code"))
                    msg, ok = "Signed in. You can close this tab and go back to " + NAME + ".", True
                except ai.AiError as e:
                    msg, ok = str(e), False
                self.st.emit("ai", {"ok": ok, "error": msg})
                return self.reply(200, f"<!doctype html><meta charset=utf-8><title>{NAME}</title><p style='font:16px system-ui;margin:3em'>{html.escape(msg)}".encode(), "text/html; charset=utf-8")
            if u.path == "/download":
                return self.download(q.get("t"))
            f = Path(u.path)
            if u.path in WEB.files:
                ct = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2",
                      ".ttf": "font/ttf", ".svg": "image/svg+xml"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self.reply(200, WEB.files[u.path], ct, {"Cache-Control": "no-cache"})
            self.reply(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionError):
            pass

    def download(self, ticket):
        t = self.st.tickets.pop(ticket, None)
        if not t:
            return self.reply(404, {"error": "That download link was already used."})
        run, fmt, name = t
        tmp = HOME / "results" / f"{ticket}.{fmt}"
        try:
            with open(tmp, "wb") as f:
                export.write(run, fmt, f, name)
            self.send_response(200)
            self.send_header("Content-Type", export.MIME[fmt])
            self.send_header("Content-Length", str(tmp.stat().st_size))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
            self.end_headers()
            with open(tmp, "rb") as f:
                while chunk := f.read(1 << 20):
                    self.wfile.write(chunk)
        finally:
            tmp.unlink(missing_ok=True)

    def do_POST(self):
        if not self.host_ok() or not secrets.compare_digest(self.headers.get("X-Studio-Token", "").encode(), self.page_token().encode()):
            return self.refuse(403, "This page is out of date. Reload it.")
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            name = self.path[5:].replace("/", "_")
            fn = getattr(self, "api_" + name, None)
            if not self.path.startswith("/api/") or not fn:
                return self.reply(404, {"error": "Not found"})
            res = fn(raw) if name == "import" else fn(json.loads(raw or b"{}"))
            self.reply(200, res if res is not None else {})
        except (UserError, TrinoError, sheets.SourceError, ai.AiError, table.TableError) as e:
            self.reply(400, {"error": str(e), "login": isinstance(e, LoginNeeded) or bool(getattr(e, "login", False)), "code": getattr(e, "code", None)})
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            traceback.print_exc()
            self.reply(500, {"error": f"{type(e).__name__}: {e}"})

    # --- API
    def api_state(self, b):
        if self.remote:
            return {"settings": remote_settings(self.st), "tabs": self.st.store.get("tabs:remote"), "version": VERSION, "build": WEB.build, "repo": REPO, "email": EMAIL, "os": OS, "launcher": NAME, "remote": True}
        return {"settings": public_settings(self.st), "tabs": self.st.store.get("tabs"),
                "bridge": claude.bridge_command(), "version": VERSION, "build": WEB.build, "repo": REPO, "email": EMAIL, "startup": startup.status(), "shortcuts": shortcuts.status(),
                "os": OS,
                "secrets": protection(), "launcher": NAME if FROZEN else {"windows": "Start QHutch on Windows.bat", "mac": "Start QHutch on Mac.command"}.get(OS, "Start QHutch on Linux.sh")}

    def api_tabs(self, b):
        self.st.store.put("tabs:remote" if self.remote else "tabs", b)  # other devices have their own tabs

    def api_startup(self, b):
        try:
            return startup.set_on(bool(b["on"]))
        except (ImportError, OSError) as e:
            raise UserError(f"The change couldn't be made: {e}")

    def api_shortcut(self, b):
        if OS != "windows":
            raise UserError("Available on Windows only.")
        try:
            return shortcuts.set_on(b["kind"], bool(b["on"]))
        except (KeyError, OSError) as e:
            raise UserError(f"The icon couldn't be changed: {e}")

    def api_quit(self, b):
        threading.Timer(0.3, self.server.shutdown).start()

    def api_lan(self, b):
        if "on" in b:
            self.st.lan.set_on(b["on"])
        return self.st.lan.status(b.get("newCode", False))

    def api_settings(self, b):
        if self.remote:
            self.st.store.save_settings({k: v for k, v in b.items() if k in SETTINGS})
            return remote_settings(self.st)
        for k in ("profiles", "aiUrls"):  # changed only where the password or key that goes with them is looked after
            b.pop(k, None)
        self.st.store.save_settings(b)
        if "favouriteSchemas" in b:
            threading.Thread(target=self.st.prefetch, daemon=True).start()
        return public_settings(self.st)

    def api_profile_save(self, b):
        st, p = self.st, b["profile"]
        p = {k: p.get(k) for k in ("id", "name", "url", "user", "auth", "catalog", "schema", "timezone", "sessionProps", "caFile", "verifyTls", "readOnly", "color", "source")}
        if not (p["url"] or "").strip():
            raise UserError("Enter the address of your Trino server.")
        p["id"] = p["id"] or uuid.uuid4().hex[:8]
        p["name"] = p["name"] or urlsplit(p["url"] if "://" in p["url"] else "https://" + p["url"]).hostname
        with st.lock:
            ps = st.store.settings()["profiles"]
            old = next((x for x in ps if x["id"] == p["id"]), None)
            ps = [p if x["id"] == p["id"] else x for x in ps] + ([] if old else [p])
            st.store.save_settings({"profiles": ps, "activeProfile": p["id"]})
        if b.get("secret"):
            st.store.secret_set("pw:" + p["id"], b["secret"])
        if old and (old["url"], old["auth"]) != (p["url"], p["auth"]):
            st.store.secret_set("tok:" + p["id"], None)
            if not b.get("secret"):
                st.store.secret_set("pw:" + p["id"], None)  # never send a password to a different server
        st.drop_client(p["id"])
        return {"id": p["id"], "settings": public_settings(st)}

    def api_profile_delete(self, b):
        st = self.st
        ps = [p for p in st.store.settings()["profiles"] if p["id"] != b["id"]]
        st.store.save_settings({"profiles": ps, "activeProfile": ps[0]["id"] if ps else None})
        for k in ("pw:", "tok:"):
            st.store.secret_set(k + b["id"], None)
        st.store.x("DELETE FROM meta WHERE profile=?", (b["id"],))
        st.drop_client(b["id"])
        return public_settings(st)

    def api_profile_test(self, b):
        self.st.drop_client(b.get("id"))  # a fresh try, even after a rejected login
        c = self.st.client(b.get("id"))
        try:
            _, rows = c.rows("SELECT version(), current_user", interactive=True)
        except TrinoError as e:
            if "current_user" not in str(e):
                raise
            rows = c.rows("SELECT 'unknown', ''", interactive=True)[1]
        threading.Thread(target=self.st.prefetch, daemon=True).start()
        return {"version": rows[0][0], "user": rows[0][1]}

    def api_profile_signout(self, b):
        self.st.store.secret_set("tok:" + b["id"], None)
        self.st.drop_client(b["id"])

    def api_login_cancel(self, b):
        c = self.st.clients.get(b["profile"])
        if c:
            c.cancel_login.set()

    def api_run(self, b):
        return {"runs": self.st.start_runs(b)}

    def api_run_status(self, b):
        return {"runs": [self.st.runs[i].summary() for i in b["ids"] if i in self.st.runs]}

    def api_run_rows(self, b):
        return self.st.run(b["id"]).page(b.get("start", 0), b.get("count", 200), b.get("sort"), b.get("desc", False), b.get("find", ""))

    def api_run_profile(self, b):
        return self.st.run(b["id"]).profile_columns()

    def api_run_pivot(self, b):
        try:
            return pivot(self.st.run(b["id"]), b)
        except PivotError as e:
            raise UserError(str(e))

    def api_run_cancel(self, b):
        for i in b["ids"]:
            if i in self.st.runs:
                r = self.st.runs[i]
                r.stop.set()
                threading.Thread(target=r.kill, daemon=True).start()

    def api_run_export(self, b):
        run, fmt = self.st.run(b["id"]), b["format"]
        if fmt not in export.MIME:
            raise UserError("Unknown format")
        t = secrets.token_urlsafe(16)
        self.st.tickets[t] = (run, fmt, f"{self.file_stem(b)}.{fmt}")
        return {"url": "/download?t=" + t}

    @staticmethod
    def file_stem(b):
        stem = re.sub(r"[^\w .-]+", "", b.get("name") or "result").strip()[:60] or "result"
        return f"{stem}_{datetime.now():%Y-%m-%d_%H%M}"

    def api_sheet_result(self, b):
        """Put a finished result into a new Google Sheet."""
        run = self.st.run(b["id"])
        if not self.st.google.signed_in():
            raise SheetSignIn("Sign in with Google first.")
        if not self.st.google.can_write():
            raise SheetAccess("Allow changes to Google Sheets first.")
        return gsheet.create(self.st.google, run, self.file_stem(b))

    def api_meta(self, b):
        st = self.st
        kind, arg = b["kind"], b.get("name", "")
        if kind == "columns":
            arg = st.full_name(arg)
        return {"items": st.lookup(kind, arg, b.get("refresh", False), b.get("interactive", False))}

    def api_meta_clear(self, b):
        self.st.store.x("DELETE FROM meta WHERE profile=?", (self.st.profile()["id"],))

    def api_suggest_tables(self, b):
        return {"known": self.st.engine.known_tables(), "cached": self.st.cached_tables()}

    def api_suggest_context(self, b):
        return {**self.st.engine.context(b["tables"]), "partners": self.st.engine.partners([t["name"] for t in b["tables"]])}

    def api_suggest_inline(self, b):
        return {"text": self.st.engine.inline(b["before"])}

    def api_format(self, b):
        sql, ok = format_sql(b["sql"])
        return {"sql": sql, "ok": ok}

    def api_base_search(self, b):
        return {"items": self.st.engine.search(b.get("q", ""), 80), "total": len(self.st.engine.docs)}

    def api_history(self, b):
        words = (b.get("q") or "").split()
        w = " AND ".join(["sql LIKE ? ESCAPE '\\'"] * len(words)) or "1=1"
        return {"items": self.st.store.q(f"SELECT * FROM history WHERE {w} ORDER BY id DESC LIMIT 200",
                                         ["%" + re.sub(r"([%_\\])", r"\\\1", x) + "%" for x in words])}

    def api_history_clear(self, b):
        self.st.store.x("DELETE FROM history")
        self.st.rebuild()

    def api_saved(self, b):
        return {"items": self.st.store.q("SELECT * FROM saved ORDER BY project IS NULL OR project = '', project COLLATE NOCASE, title COLLATE NOCASE"),
                "lists": self.st.store.get("sheet:lists") or {}}

    def api_saved_put(self, b):
        st = self.st.store
        if b.get("id"):
            i = b["id"]
            st.x("UPDATE saved SET title=?, sql=?, ts=? WHERE id=?", (b["title"], b["sql"], time.time(), i))
            for k in ("project", "requester", "notes"):
                if k in b:
                    st.x(f"UPDATE saved SET {k}=? WHERE id=?", (b[k].strip(), i))
        else:
            i = st.x("INSERT INTO saved(ts,title,sql,project,requester,notes) VALUES(?,?,?,?,?,?)",
                     (time.time(), b["title"], b["sql"], (b.get("project") or "").strip(), (b.get("requester") or "").strip(), (b.get("notes") or "").strip()))
        threading.Thread(target=self.st.rebuild, daemon=True).start()
        return {"id": i}

    def api_saved_delete(self, b):
        self.st.store.x("DELETE FROM saved WHERE id=?", (b["id"],))
        threading.Thread(target=self.st.rebuild, daemon=True).start()

    def api_sheet_tabs(self, b):
        return push.tabs(self.st.google, b["url"])

    def api_sheet_layout(self, b):
        lay = push.layout(self.st.google, b["url"], b["tab"])
        return {k: lay[k] for k in ("kind", "fields", "projects", "people")}

    def api_sheet_setup(self, b):
        """Remember the sheet, the tab and what goes into each column."""
        if not b.get("url"):
            self.st.store.save_settings({"sheetSetup": {}})
            return public_settings(self.st)
        lay = push.layout(self.st.google, b["url"], b["tab"])
        fields = [{"name": f["name"], "from": f["from"] if f["from"] in push.FROM else "", "text": (f.get("text") or "").strip()} for f in b["fields"]]
        setup = {"url": b["url"], "tab": b["tab"], "kind": lay["kind"], "fields": fields}
        push.match(setup, lay)
        self.st.store.save_settings({"sheetSetup": setup, "pushUrl": b["url"], "pushTab": b["tab"]})
        self.st.store.put("sheet:lists", {"projects": lay["projects"], "people": lay["people"]})
        return public_settings(self.st)

    def api_sheet_push(self, b):
        """Add one saved query as a new row. The sheet is an archive: it is never changed or cleaned up from here."""
        st = self.st
        if not st.google.can_write():
            raise SheetAccess("Allow changes to Google Sheets first.")
        x = next(iter(st.store.q("SELECT * FROM saved WHERE id=?", (b["id"],))), None)
        if not x:
            raise UserError("Save the query first.")
        x, sha = dict(x), hashlib.sha256(x["sql"].encode()).hexdigest()[:16]
        was = json.loads(x["pushed"]) if x["pushed"] else None
        if was and was.get("sha", sha) == sha and not b.get("again"):
            raise AlreadyAdded(f"This version is already in {was['tab']}.")
        with st.push_lock:  # two quick clicks must not add two rows
            now = st.store.q("SELECT pushed FROM saved WHERE id=?", (b["id"],))
            if now and now[0]["pushed"] != x["pushed"]:
                raise AlreadyAdded("This version was added a moment ago.")
            r = push.add(st.google, st.store.settings()["sheetSetup"], {k: x[k] or "" for k in ("title", "project", "requester", "notes", "sql")})
            st.store.x("UPDATE saved SET pushed=? WHERE id=?", (json.dumps({"ts": time.time(), "tab": r["tab"], "link": r["link"], "sha": sha}), b["id"]))
        st.store.put("sheet:lists", {"projects": r.pop("projects"), "people": r.pop("people")})
        return r

    def table_client(self, pid):
        p = self.st.profile(pid)
        if p.get("readOnly"):
            raise UserError(f"{p['name']} is set to read only. Change that in Settings, Connections to add rows.")
        return self.st.client(p["id"])

    def api_table_look(self, b):
        """The columns of a table, or the statement that would create it."""
        cols = table.columns(self.table_client(b.get("profile")), b["table"])
        return {"columns": cols, "create": table.create_sql(b["table"]) if cols is None else None}

    def api_table_create(self, b):
        """Only after the person has seen this very statement."""
        if b.get("sql") != table.create_sql(b["table"]):
            raise UserError("The table name has changed. Check it again.")
        c = self.table_client(b.get("profile"))
        c.rows(b["sql"], interactive=True)
        return {"columns": table.columns(c, b["table"])}

    def api_table_setup(self, b):
        st = self.st
        if not b.get("table"):
            st.store.save_settings({"tableSetup": {}})
            return public_settings(st)
        p = st.profile(b.get("profile"))
        fields = [{"name": f["name"], "from": f["from"] if f["from"] in table.FROM else "", "text": (f.get("text") or "").strip()} for f in b["fields"]]
        setup = {"profile": p["id"], "table": b["table"].strip(), "fields": fields}
        cols = table.columns(self.table_client(p["id"]), b["table"])
        if cols is None:
            raise UserError("That table does not exist.")
        table.check(setup, cols)
        st.store.save_settings({"tableSetup": setup})
        return public_settings(st)

    def api_table_push(self, b):
        """Add saved queries as new rows, all in one statement. The table is an archive: it is never changed from here."""
        st, setup = self.st, self.st.store.settings()["tableSetup"]
        if not setup.get("table"):
            raise table.SetupNeeded("Choose the table first.")
        with st.push_lock:  # two quick clicks must not add two rows
            todo, sha = [], lambda x: hashlib.sha256((setup["table"] + "\0" + x["sql"]).encode()).hexdigest()[:16]
            for i in b["ids"][:500]:
                x = next(iter(st.store.q("SELECT * FROM saved WHERE id=?", (i,))), None)
                if not x:
                    raise UserError("Save the query first.")
                if x["tabled"] and json.loads(x["tabled"])["sha"] == sha(x) and not b.get("again"):
                    if len(b["ids"]) == 1:
                        raise AlreadyAdded(f"This version is already in {setup['table']}.")
                    continue
                todo.append(x)
            if todo:
                table.add(self.table_client(setup["profile"]), setup, todo)
                for x in todo:
                    st.store.x("UPDATE saved SET tabled=? WHERE id=?", (json.dumps({"ts": time.time(), "table": setup["table"], "sha": sha(x)}), x["id"]))
        return {"added": len(todo), "table": setup["table"]}

    def api_source_add(self, b):
        sheets.sheet_id(b["url"])
        src = {"id": uuid.uuid4().hex[:8], "type": "gsheet", "name": b.get("name") or "Google Sheet", "url": b["url"].strip(),
               "tabs": b.get("tabs", ""), "sqlCol": b.get("sqlCol", ""), "titleCol": b.get("titleCol", ""), "enabled": True}
        s = self.st.store.settings()["sources"] + [src]
        self.st.store.save_settings({"sources": s})
        self.st.sync(src["id"])
        return public_settings(self.st)

    def api_source_sync(self, b):
        self.st.sync(b["id"])
        return public_settings(self.st)

    def api_source_delete(self, b):
        self.st.store.save_settings({"sources": [s for s in self.st.store.settings()["sources"] if s["id"] != b["id"]]})
        self.st.store.replace_corpus(b["id"], [])
        self.st.rebuild()
        return public_settings(self.st)

    def api_import(self, raw):
        from urllib.parse import unquote
        name = os.path.basename(unquote(self.headers.get("X-File-Name", "queries.sql")))
        items = sheets.from_file(name, raw)
        if not items:
            raise UserError(f"No SQL found in {name}.")
        self.st.add_source(name, items)
        return {"count": len(items), "settings": public_settings(self.st)}

    def api_google_start(self, b):
        if b.get("clientId"):
            self.st.store.save_settings({"googleClientId": b["clientId"].strip()})
        if b.get("clientSecret"):
            self.st.store.secret_set("google:secret", b["clientSecret"].strip())
        return {"url": self.st.google.start(f"http://127.0.0.1:{self.st.port}/oauth/google/callback", b.get("write", False))}

    def api_google_signout(self, b):
        self.st.store.secret_set("google:refresh", None)
        self.st.store.put("googleScope", "")
        self.st.google.access = (None, 0)
        return public_settings(self.st)

    def api_claude_status(self, b):
        return claude.status(self.st.store.settings()["claudePath"])

    def api_claude_signin(self, b):
        try:
            claude.sign_in(self.st.store.settings()["claudePath"])
        except (OSError, RuntimeError) as e:
            raise UserError(str(e))

    def api_claude_send(self, b):
        cid = uuid.uuid4().hex[:8]
        self.st.chats = {k: v for k, v in self.st.chats.items() if not v.done}
        st, s = self.st, self.st.store.settings()
        pid = b.get("ai") or s["ai"]
        if pid == "claude":
            st.chats[cid] = claude.Chat(b["prompt"], s, b.get("session"))
        else:
            name, rows = ai.config(st.store, pid)["name"], ai.rows_allowed(s, pid)
            st.chats[cid] = ai.Chat(b["prompt"], st.store, pid, lambda tool, args: st.bridge(tool, args, rows, name), b.get("session"))
        return {"id": cid}

    def api_ai_setup(self, b):
        ai.setup(self.st.store, b)
        return public_settings(self.st)

    def api_ai_models(self, b):
        return {"models": ai.models(self.st.store, b["id"])}

    def api_ai_signin(self, b):
        return {"url": self.st.ai_signin.start(self.st.port)}

    def api_claude_poll(self, b):
        c = self.st.chats.get(b["id"])
        if not c:
            raise UserError("That conversation ended.")
        t0, n = time.time(), b.get("have", 0)
        while not c.done and len(c.text) <= n and time.time() - t0 < 15:
            time.sleep(0.1)
        done = c.done
        return {"text": c.text, "done": done, "error": c.error, "login": c.login, "session": c.session, "tools": c.tools}

    def api_claude_stop(self, b):
        c = self.st.chats.get(b["id"])
        if c:
            c.stop()

    def api_events(self, b):
        return self.st.wait_events(b.get("after", 0))

    def api_bridge(self, b):
        return self.st.bridge(b["tool"], b.get("args") or {})

    def api_ask_answer(self, b):
        x = self.st.asks.get(b["id"])
        if x and x["state"] == "waiting":
            x.update(state="approved" if b.get("run") else "rejected", run=b.get("run"))
            x["event"].set()


LOGIN = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{name}</title>
<style>body{{font:16px system-ui;background:#f0f4f7;color:#16242e;display:grid;place-items:center;min-height:95vh;margin:0}}form{{background:#fff;padding:28px;border-radius:14px;width:min(320px,86vw)}}
h1{{font-size:20px}}input,button{{font:inherit;width:100%;box-sizing:border-box;padding:11px;border-radius:8px;border:1px solid #b9c7d1}}input{{text-transform:uppercase;letter-spacing:2px;margin:6px 0 14px}}
button{{background:#0d5c75;color:#fff;border:0;font-weight:650}}p{{color:#b3261e}}small{{color:#51636f;display:block;margin-top:14px}}</style>
<form method=post action=/login><h1>{name}</h1><label for=c>Access code</label><input id=c name=code autocomplete=off autocapitalize=characters autofocus required maxlength=20>
<p role=alert>{error}</p><button>Open</button><small>The code is in {name} on the computer it runs on: Settings, Network.</small></form>"""


class Remote(Handler):
    """The same app for another device on the network: a code first, then only the calls listed in lan.py."""
    remote = True
    timeout = 60

    def host_ok(self):
        ip = self.connection.getsockname()[0]
        return private(self.client_address[0]) and self.headers.get("Host") == f"{ip}:{self.st.port}"

    def session(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "qhutch":
                return self.st.lan.token(v)
        return None

    def page_token(self):
        return self.session() or secrets.token_urlsafe(32)  # without a session nothing can match

    def login_page(self, code=200, error=""):
        self.close_connection = True
        self.reply(code, LOGIN.format(name=html.escape(NAME), error=html.escape(error)).encode(), "text/html; charset=utf-8", {
            "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Connection": "close",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})

    def do_GET(self):
        if not self.host_ok():
            return self.reply(403, {"error": "Wrong host"})
        path = urlsplit(self.path).path
        if not self.session():
            return self.login_page() if path == "/" else self.reply(403, {"error": "Enter the access code first."})
        if path.startswith("/oauth/"):
            return self.reply(404, {"error": "Not found"})
        super().do_GET()

    def do_POST(self):
        if self.path == "/login" and self.host_ok():
            try:
                raw = self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 1 << 16)))
            except (OSError, ValueError):
                raw = b""
            typed = parse_qs(raw[:500].decode("utf-8", "replace")).get("code", [""])[0]
            try:
                sid = self.st.lan.sign_in(typed)
            except PermissionError as e:
                return self.login_page(429, str(e))
            if not sid:
                return self.login_page(403, "That code isn't right.")
            return self.reply(303, b"", "text/plain", {"Location": "/", "Cache-Control": "no-store",
                                                       "Set-Cookie": f"qhutch={sid}; Path=/; Max-Age={7 * 86400}; HttpOnly; SameSite=Strict"})
        if self.host_ok() and self.session() and self.path[5:].replace("/", "_") not in ALLOWED:
            return self.refuse(403, "This is only possible on the computer the app runs on.")
        super().do_POST()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"  # on Windows this would let two copies share a port

    def server_bind(self):  # without http.server's lookup of this computer's name, which can take many seconds on a Mac
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a browser closing its connection is not an error
            super().handle_error(request, client_address)


def running():
    try:
        info = json.loads((HOME / "server.json").read_text())
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{info['port']}/ping", timeout=2) as r:
            if json.loads(r.read()).get("app") in (SLUG, "trino-studio"):
                return f"http://127.0.0.1:{info['port']}/"
    except (OSError, ValueError, KeyError):
        return None


def show_tray(st, url, stop, bye):
    """The icon by the clock on Windows, or in the menu bar on a Mac. The app works the same without it."""
    if OS == "linux" or os.environ.get("QHUTCH_NO_TRAY"):
        return None
    try:
        if OS == "mac":
            from . import tray_mac as tray
            if not tray.has_screen():
                return None
        else:
            from . import tray
    except (ImportError, OSError, AttributeError):
        return None
    live = lambda: sum(not r.ended for r in st.runs.values())

    def tip():
        lan = st.lan.order if st.lan.on() else []
        return f"{NAME} is running\n" + (f"Network: http://{lan[0]}:{st.port}" if lan else "This computer only")

    def copied(what, text):
        tray.copy(text)
        t.say(f"{what} copied", text if what != "Access code" else "Enter it on the other device.")

    def leave():
        n = live()
        if not n or tray.confirm(f"{n} {'query is' if n == 1 else 'queries are'} still running and will be killed. Quit {NAME}?"):
            stop()

    def items():
        out, n = [(f"Open {NAME}", lambda: webbrowser.open(url)), None], live()
        if st.lan.on():
            for ip in st.lan.order:
                a = f"http://{ip}:{st.port}"
                out.append((f"Copy network address: {a}", lambda a=a: copied("Network address", a)))
            if not st.lan.order:
                out.append(("Not on a private network at the moment", None))
            out.append(("Copy access code", lambda: copied("Access code", st.lan.status()["code"])))
        else:
            out.append(("Network access is off", None))
        out += [("Network settings", lambda: webbrowser.open(url + "#network")), None]
        if n:
            out.append((f"{n} {'query' if n == 1 else 'queries'} running", None))
        return out + [(f"Quit {NAME}", leave)]

    if OS == "mac":
        def again():  # the app's icon was opened while it is running
            print(NAME, "was opened again")
            webbrowser.open(url)
        t = tray.Tray(tip, items, again, bye)
        return t
    first = not st.store.get("trayHello")
    st.store.put("trayHello", True)
    t = tray.Tray(tip, items, (f"{NAME} is running", "Its icon is here by the clock, perhaps behind the small arrow. Right-click it for the network address or to quit.") if first else None)
    return t


def serve(port=8765, open_browser=True):
    url = running()
    if url:
        print(NAME, "is already open at", url)
        if open_browser:
            webbrowser.open(url)
        return
    srv = None
    for p in range(port, port + 20):
        try:
            srv = Server(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if not srv:
        sys.exit(f"Ports {port} to {port + 19} are all in use.")
    WEB.files  # read before the first request, see Web
    st = Handler.st = Studio()
    st.store.upgrade_secrets()
    st.port = srv.server_address[1]
    st.lan = Lan(st.store, st.port, lambda ip: Server((ip, st.port), Remote))
    (HOME / "server.json").write_text(json.dumps({"port": st.port, "token": st.token}))
    url = f"http://127.0.0.1:{st.port}/"
    print(f"{NAME} is running at {url}\nTo stop it: Settings, Start and stop."
          + ("" if FROZEN else " Or close this window."))
    if open_browser:
        threading.Timer(0.4, webbrowser.open, (url,)).start()
    def ask_to_stop(*a):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, ask_to_stop)  # signing out on Mac and Linux: end running queries first
    def bye(done=[]):  # once only, whoever asks first
        if done:
            return
        done.append(True)
        live = [threading.Thread(target=r.kill, daemon=True) for r in st.runs.values() if not r.ended]
        for t in live:  # don't leave queries running on the cluster
            t.start()
        for t in live:
            t.join(5)
        (HOME / "server.json").unlink(missing_ok=True)

    icon = show_tray(st, url, lambda: threading.Thread(target=srv.shutdown, daemon=True).start(), bye)
    try:
        if icon and OS == "mac":  # macOS wants the main thread for the menu
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            icon.run(t.is_alive)
        else:
            srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bye()
        if icon:
            icon.close()
