"""Trino client over the plain HTTP protocol. Standard library only."""
import base64, gzip, http.client, json, os, re, select, socket, ssl, threading, time, urllib.request
from array import array
from urllib.parse import quote, unquote, urlsplit

from .brand import SLUG
from .store import HOME

SOURCE = SLUG  # default X-Trino-Source; override per connection


class TrinoError(Exception):
    def __init__(self, msg, info=None):
        super().__init__(msg)
        self.info = info or {}


class LoginNeeded(TrinoError):
    pass


class Http:
    """Small keep-alive HTTP pool that honours system proxies and the Windows certificate store."""

    def __init__(self, verify=True, ca_file=None):
        self.ctx = ssl.create_default_context()
        # Python 3.13 rejects many company certificates in strict mode.
        self.ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        if ca_file:
            self.ctx.load_verify_locations(ca_file)
        if not verify:
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        self.idle, self.lock = {}, threading.Lock()

    def _connect(self, scheme, host, port, timeout):
        proxy = None
        if not urllib.request.proxy_bypass(host) and host not in ("localhost", "127.0.0.1"):
            proxy = urllib.request.getproxies().get(scheme)
        if proxy:
            p = urlsplit(proxy if "://" in proxy else "http://" + proxy)
            if scheme == "https":
                c = http.client.HTTPSConnection(p.hostname, p.port or 8080, timeout=timeout, context=self.ctx)
                hdr = {}
                if p.username:
                    cred = f"{unquote(p.username)}:{unquote(p.password or '')}"
                    hdr["Proxy-Authorization"] = "Basic " + base64.b64encode(cred.encode()).decode()
                c.set_tunnel(host, port, hdr)
            else:
                c = http.client.HTTPConnection(p.hostname, p.port or 8080, timeout=timeout)
                c.via_proxy = True
            return c
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=self.ctx)
        return http.client.HTTPConnection(host, port, timeout=timeout)

    @staticmethod
    def _fresh(conn, since, method):
        """Whether a kept connection can be used again. Firewalls, VPNs and security software cut quiet ones without a
        word, so anything that must not be sent twice only ever goes over one used in the last few seconds."""
        if not conn.sock or time.time() - since > (50 if method == "GET" else 3):
            return False
        try:
            return not select.select([conn.sock], [], [], 0)[0]  # something to read before asking means it was closed
        except (OSError, ValueError):
            return False

    def request(self, method, url, headers=None, body=None, timeout=90):
        u = urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
        key = (u.scheme, u.hostname, port)
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        headers = {"Accept-Encoding": "gzip", **(headers or {})}
        conn = None
        with self.lock:
            pool = self.idle.setdefault(key, [])
            while pool and not conn:
                c, since = pool.pop()
                if self._fresh(c, since, method):
                    conn = c
                else:
                    c.close()
        reused = conn is not None
        while True:
            sent = False
            try:
                conn = conn or self._connect(*key, timeout)
                conn.timeout = timeout
                if conn.sock:
                    conn.sock.settimeout(timeout)
                conn.request(method, url if getattr(conn, "via_proxy", False) else path, body=body, headers=headers)
                sent = True
                r = conn.getresponse()
                data = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                if r.will_close:
                    conn.close()
                else:
                    with self.lock:
                        pool.append((conn, time.time()))
                return r.status, r.headers, data
            except Exception as e:
                if conn:
                    conn.close()
                conn = None
                # A kept connection may have died just now. Ask once more over a new one, unless the server may already
                # have the whole request and doing it twice would matter: a query must never start twice.
                gone = isinstance(e, (ConnectionError, http.client.RemoteDisconnected, ssl.SSLEOFError, ssl.SSLZeroReturnError))
                if not (reused and gone and (method in ("GET", "DELETE") or not sent)):
                    raise
                reused = False


def explain_network(e, url):
    host = urlsplit(url).netloc
    if isinstance(e, ssl.SSLCertVerificationError):
        return (f"The certificate from {host} isn't trusted ({e.verify_message}). "
                "Add your company CA file in Settings, Connections.")
    if isinstance(e, socket.gaierror):
        return f"Can't find {host}. Check the address, and that your VPN is connected."
    if isinstance(e, ConnectionRefusedError):
        return f"{host} refused the connection. Check the port."
    if isinstance(e, TimeoutError):
        return f"{host} didn't answer in time. Check your VPN."
    return f"Couldn't reach {host}: {e}"


class Client:
    """One connection profile. Holds login state shared by every query on it."""

    def __init__(self, profile, store, emit):
        self.p, self.store, self.emit = profile, store, emit
        base = (profile.get("url") or "").strip().rstrip("/")
        if base and "://" not in base:
            base = "https://" + base
        self.base = base
        self.http = Http(profile.get("verifyTls", True), profile.get("caFile") or None)
        self.password = store.secret_get("pw:" + profile["id"])
        self.token = store.secret_get("tok:" + profile["id"])
        self.login_lock = threading.Lock()
        self.login = None  # {"url":..., "error":...} while a browser sign-in is open
        self.cancel_login = threading.Event()
        self.rejected = False  # set after a 401, so background lookups can't lock the account

    # --- auth
    def _auth_header(self):
        m = self.p.get("auth", "none")
        if self.rejected:
            raise LoginNeeded("Trino didn't accept this login. Check it in Settings, Connections, then press Save and connect.")
        if m == "password":
            if not self.password:
                raise LoginNeeded("Enter your password in Settings, Connections.")
            if not self.base.startswith("https"):
                raise TrinoError("Trino only accepts a password over https. Change the address to https://")
            raw = f"{self.p.get('user', '')}:{self.password}".encode()
            return "Basic " + base64.b64encode(raw).decode()
        if m == "jwt" and self.password:
            return "Bearer " + self.password
        if m == "browser" and self.token:
            return "Bearer " + self.token
        return None

    def _browser_login(self, challenge, used_token, interactive, cancelled):
        if not interactive:
            raise LoginNeeded("Sign in to load tables.")
        fields = dict(re.findall(r'(x_\w+_server)="([^"]+)"', challenge or ""))
        token_url, open_url = fields.get("x_token_server"), fields.get("x_redirect_server")
        if not token_url:
            raise TrinoError("This Trino server doesn't offer browser sign-in (it sent: "
                             f"{(challenge or 'no login challenge')[:120]}). Use username and password instead.")
        with self.login_lock:
            if self.token and self.token != used_token:
                return  # another query finished signing in while we waited
            self.cancel_login.clear()
            self.login = {"url": open_url}
            self.emit("login", {"profile": self.p["id"], "url": open_url})
            try:
                deadline = time.time() + 300
                while time.time() < deadline:
                    if self.cancel_login.is_set() or cancelled():
                        raise LoginNeeded("Sign-in was cancelled.")
                    st, _, body = self.http.request("GET", token_url, timeout=60)
                    if st != 200:
                        raise TrinoError(f"Sign-in failed: the server answered {st} {body[:200].decode('utf8', 'replace')}")
                    d = json.loads(body)
                    if d.get("token"):
                        self.token = d["token"]
                        self.store.secret_set("tok:" + self.p["id"], self.token)
                        self.emit("login_done", {"profile": self.p["id"], "ok": True})
                        return
                    if d.get("error"):
                        raise TrinoError("Sign-in failed: " + str(d["error"]))
                    token_url = d.get("nextUri") or token_url
                    time.sleep(0.3)
                raise TrinoError("Sign-in timed out after 5 minutes. Run the query again to retry.")
            except TrinoError as e:
                self.emit("login_done", {"profile": self.p["id"], "ok": False, "error": str(e)})
                raise
            finally:
                self.login = None

    # --- transport with retries
    def call(self, method, url, headers=None, body=None, interactive=True, cancelled=lambda: False):
        same_host = urlsplit(url).hostname == urlsplit(self.base).hostname
        delay, logins, t0 = 0.1, 0, time.time()
        while True:
            h = dict(headers or {})
            used = self.token
            auth = self._auth_header()
            if auth and same_host:
                h["Authorization"] = auth
            try:
                st, rh, data = self.http.request(method, url, h, body)
            except (OSError, http.client.HTTPException) as e:
                # A lost poll can be repeated; a lost POST might already have started the query.
                if method == "GET" and time.time() - t0 < 60 and not cancelled() \
                        and not isinstance(e, ssl.SSLCertVerificationError):
                    time.sleep(delay); delay = min(delay * 2, 5)
                    continue
                raise TrinoError(explain_network(e, url))
            if st in (502, 503, 504, 429) or (st == 200 and not data and method == "GET"):
                if time.time() - t0 > 120 or cancelled():
                    raise TrinoError(f"The Trino gateway keeps answering {st}. Try again in a minute.")
                wait = rh.get("Retry-After", "")
                time.sleep(min(int(wait), 30) if wait.isdigit() else delay)
                delay = min(delay * 2, 5)
                continue
            if st == 401 and self.p.get("auth") == "browser":
                logins += 1
                if logins > 2:
                    raise TrinoError("Trino rejected the sign-in twice. Check that this account has access.")
                self._browser_login(", ".join(rh.get_all("WWW-Authenticate") or []), used, interactive, cancelled)
                t0 = time.time()
                continue
            if st == 401:
                self.rejected = True
                raise LoginNeeded("Trino didn't accept this login. Check the username and password in Settings, Connections.")
            if st == 403:
                raise TrinoError("Trino refused access: " + data[:300].decode("utf8", "replace"))
            if st >= 300 and not (method == "DELETE" and st in (404, 410)):  # already gone counts as cancelled
                loc = f" It redirected to {rh.get('Location')}." if rh.get("Location") else ""
                raise TrinoError(f"{url} answered {st}.{loc} {data[:300].decode('utf8', 'replace')}")
            return rh, data

    def user_header(self):
        # With browser sign-in the server takes the name from the login when this is absent.
        return {"X-Trino-User": self.p["user"]} if self.p.get("user") else {}

    def headers(self, session):
        h = {
            **self.user_header(),
            "X-Trino-Source": self.p.get("source") or SOURCE,
            "X-Trino-Client-Capabilities": "PARAMETRIC_DATETIME",
            "Content-Type": "text/plain; charset=utf-8",
        }
        cat = session.get("catalog") or self.p.get("catalog")
        # The default schema belongs to the default catalog.
        sch = session.get("schema") or (self.p.get("schema") if cat == self.p.get("catalog") else None)
        if cat:
            h["X-Trino-Catalog"] = cat
            if sch:
                h["X-Trino-Schema"] = sch
        if self.p.get("timezone"):
            h["X-Trino-Time-Zone"] = self.p["timezone"]
        props = {**parse_props(self.p.get("sessionProps")), **session.get("props", {})}
        if props:
            h["X-Trino-Session"] = ",".join(f"{k}={quote(str(v), safe='')}" for k, v in props.items())
        if session.get("prepared"):
            h["X-Trino-Prepared-Statement"] = ",".join(f"{quote(k, safe='')}={quote(v, safe='')}"
                                                       for k, v in session["prepared"].items())
        if session.get("txn"):
            h["X-Trino-Transaction-Id"] = session["txn"]
        return h

    def apply_headers(self, rh, session):
        if rh.get("X-Trino-Set-Catalog"):
            session["catalog"], session["schema"] = rh["X-Trino-Set-Catalog"], None
        if rh.get("X-Trino-Set-Schema"):
            session["schema"] = rh["X-Trino-Set-Schema"]
        for v in rh.get_all("X-Trino-Set-Session") or []:
            k, _, val = v.partition("=")
            session.setdefault("props", {})[k.strip()] = unquote(val.strip())
        for v in rh.get_all("X-Trino-Clear-Session") or []:
            session.get("props", {}).pop(v.strip(), None)
        for v in rh.get_all("X-Trino-Added-Prepare") or []:
            k, _, val = v.partition("=")
            session.setdefault("prepared", {})[unquote(k)] = unquote(val)
        for v in rh.get_all("X-Trino-Deallocated-Prepare") or []:
            session.get("prepared", {}).pop(unquote(v), None)
        if rh.get("X-Trino-Started-Transaction-Id"):
            session["txn"] = rh["X-Trino-Started-Transaction-Id"]
        if rh.get("X-Trino-Clear-Transaction-Id"):
            session.pop("txn", None)

    def statement(self, sql, session=None, interactive=True, cancelled=lambda: False):
        """Yield every response page of a statement."""
        session = {} if session is None else session
        if not self.base:
            raise TrinoError("Add your Trino address in Settings, Connections.")
        rh, data = self.call("POST", self.base + "/v1/statement", self.headers(session), sql.encode(),
                             interactive, cancelled)
        while True:
            try:
                page = json.loads(data)
            except ValueError:
                raise TrinoError("That address answered, but not like a Trino server. Check it in Settings, Connections.")
            self.apply_headers(rh, session)
            yield page
            nxt = page.get("nextUri")
            if not nxt:
                return
            if cancelled():  # Run.kill has already told Trino
                return
            rh, data = self.call("GET", nxt, self.user_header(), None, interactive, cancelled)

    def kill(self, next_uri):
        """Cancel on the cluster. True when Trino confirms it."""
        try:
            self.call("DELETE", next_uri, self.user_header(), interactive=False)
            return True
        except TrinoError:
            return False

    def rows(self, sql, interactive=False):
        cols, out = [], []
        for page in self.statement(sql, interactive=interactive):
            if page.get("error"):
                raise TrinoError(page["error"].get("message", "Query failed"), page["error"])
            cols = [c["name"] for c in page.get("columns") or []] or cols
            out += page.get("data") or []
        return cols, out


def parse_props(text):
    out = {}
    for line in re.split(r"[\n,]+", text or ""):
        k, eq, v = line.partition("=")
        if eq and k.strip():
            out[k.strip()] = v.strip()
    return out


STAT_KEYS = ("state queued scheduled nodes totalSplits queuedSplits runningSplits completedSplits cpuTimeMillis "
             "wallTimeMillis queuedTimeMillis elapsedTimeMillis processedRows processedBytes physicalInputBytes "
             "physicalWrittenBytes peakMemoryBytes spilledBytes progressPercentage").split()


def stages(s, depth=0, out=None):
    out = [] if out is None else out
    if s:
        out.append({"id": s.get("stageId"), "depth": depth, "state": s.get("state"), "done": s.get("done"),
                    "nodes": s.get("nodes"), "total": s.get("totalSplits"), "completed": s.get("completedSplits"),
                    "running": s.get("runningSplits"), "queued": s.get("queuedSplits"),
                    "cpu": s.get("cpuTimeMillis"), "rows": s.get("processedRows"), "bytes": s.get("processedBytes")})
        for c in s.get("subStages") or []:
            stages(c, depth + 1, out)
    return out


class Run:
    """A single statement. Rows are spooled to a file so large results don't fill memory."""
    seq = 0

    def __init__(self, sql, tab, profile_id, cap, offset=0):
        Run.seq += 1
        self.id = f"r{int(time.time())}_{Run.seq}"
        self.sql, self.tab, self.profile, self.cap, self.offset = sql, tab, profile_id, cap, offset
        self.state, self.error, self.stats, self.stages, self.warnings = "waiting", None, {}, [], []
        self.columns, self.qid, self.info, self.update = [], None, None, None
        self.nrows, self.capped, self.started, self.ended = 0, False, None, None
        self.first_row_ms = None
        self.offsets = array("Q")
        self.path = HOME / "results" / (self.id + ".jsonl")
        self.stop = threading.Event()
        self.client, self.next, self.killed = None, None, None  # killed: None until asked, then whether Trino confirmed
        self.view_cache = {}
        self.io = threading.Lock()

    def kill(self):
        """End the query on the cluster now, without waiting for the page being fetched."""
        self.stop.set()
        if self.next and not self.ended and not self.killed:
            self.killed = self.client.kill(self.next)

    def execute(self, client, session):
        self.client = client
        if self.stop.is_set():
            self.state, self.ended = "cancelled", time.time()
            return
        self.state, self.started = "running", time.time()
        last = None
        try:
            with open(self.path, "wb") as f:
                pos = 0
                for page in client.statement(self.sql, session, cancelled=self.stop.is_set):
                    last = self.next = page.get("nextUri")
                    if self.stop.is_set() and last and not self.killed:
                        self.killed = client.kill(last)  # stopped before Trino had given us an address
                    self.qid, self.info = page.get("id") or self.qid, page.get("infoUri") or self.info
                    st = page.get("stats") or {}
                    self.stats = {k: st[k] for k in STAT_KEYS if k in st}
                    self.stages = stages(st.get("rootStage")) or self.stages
                    self.warnings = [w.get("message") for w in page.get("warnings") or []] or self.warnings
                    self.update = page.get("updateType") or self.update
                    if page.get("updateCount") is not None:
                        self.stats["updateCount"] = page["updateCount"]
                    if page.get("columns") and not self.columns:
                        self.columns = [{"name": c["name"], "type": c["type"]} for c in page["columns"]]
                    if page.get("error"):
                        e = page["error"]
                        raise TrinoError(e.get("message", "Query failed"), e)
                    data = page.get("data") or []
                    if data and self.first_row_ms is None:
                        self.first_row_ms = int((time.time() - self.started) * 1000)
                    if self.cap and self.nrows + len(data) > self.cap:
                        data, self.capped = data[: self.cap - self.nrows], True
                    chunk = bytearray()
                    for row in data:
                        self.offsets.append(pos + len(chunk))
                        chunk += json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
                    f.write(chunk)
                    f.flush()
                    pos += len(chunk)
                    self.nrows += len(data)
                    if self.capped:
                        if last:
                            client.kill(last)
                        break
            self.state = "cancelled" if self.stop.is_set() and not self.capped else "finished"
        except TrinoError as e:
            user_stop = self.stop.is_set() or e.info.get("errorName") == "USER_CANCELED"
            self.state = "cancelled" if user_stop else "failed"
            loc = e.info.get("errorLocation") or {}
            line, col = loc.get("lineNumber"), loc.get("columnNumber")
            if line is None:
                m = re.match(r"line (\d+):(\d+): ", str(e))
                line, col = (int(m[1]), int(m[2])) if m else (None, None)
            self.error = {"message": str(e), "name": e.info.get("errorName"), "type": e.info.get("errorType"),
                          "line": line, "col": col, "login": isinstance(e, LoginNeeded)}
        except Exception as e:  # keep the tab usable whatever happens
            self.state, self.error = "failed", {"message": f"{type(e).__name__}: {e}"}
        finally:
            self.ended = time.time()

    @property
    def elapsed_ms(self):
        if not self.started:
            return 0
        return int(((self.ended or time.time()) - self.started) * 1000)

    def summary(self):
        return {"id": self.id, "tab": self.tab, "sql": self.sql, "offset": self.offset, "state": self.state,
                "error": self.error, "stats": self.stats, "stages": self.stages, "warnings": self.warnings,
                "columns": self.columns, "qid": self.qid, "info": self.info, "update": self.update,
                "nrows": self.nrows, "capped": self.capped, "elapsed": self.elapsed_ms,
                "killed": self.killed, "firstRowMs": self.first_row_ms, "started": self.started}

    def iter_rows(self):
        n, seen = self.nrows, 0
        if not n or not self.path.exists():
            return
        with open(self.path, "rb") as f:
            for line in f:
                yield json.loads(line)
                seen += 1
                if seen >= n:
                    return

    def _view(self, sort, desc, find):
        """Row order after sorting and filtering, cached per result."""
        key = (sort, desc, find, self.nrows)
        with self.io:
            if key in self.view_cache:
                return self.view_cache[key]
        needle, keys, idx = (find or "").lower(), [], []
        num = sort is not None and is_numeric(self.columns[sort]["type"])
        for i, row in enumerate(self.iter_rows()):
            if needle and not any(needle in cell_text(v).lower() for v in row):
                continue
            idx.append(i)
            if sort is not None:
                v = row[sort]
                keys.append(None if v is None else to_number(v) if num else cell_text(v))
        if sort is not None:
            order = sorted((k for k in range(len(idx)) if keys[k] is not None), key=keys.__getitem__, reverse=desc)
            idx = [idx[k] for k in order] + [idx[k] for k in range(len(idx)) if keys[k] is None]
        with self.io:
            self.view_cache = {key: idx}
        return idx

    def page(self, start, count, sort=None, desc=False, find=""):
        count = min(count, 1000)
        view = self._view(sort, desc, find) if (sort is not None or find) else None
        total = len(view) if view is not None else self.nrows
        ids = view[start:start + count] if view is not None else range(start, min(start + count, total))
        out = []
        if total and len(ids):
            with open(self.path, "rb") as f:
                for i in ids:
                    f.seek(self.offsets[i])
                    out.append([js_safe(v) for v in json.loads(f.readline())])
        return {"rows": out, "total": total}

    def profile_columns(self):
        """Per-column summary for the Summary tab."""
        n = len(self.columns)
        num = [is_numeric(c["type"]) for c in self.columns]
        nulls, mn, mx, tot = [0] * n, [None] * n, [None] * n, [0.0] * n
        counts, over = [dict() for _ in range(n)], [False] * n
        total = 0
        for row in self.iter_rows():
            total += 1
            for i, v in enumerate(row):
                if v is None:
                    nulls[i] += 1
                    continue
                t = cell_text(v)
                k = to_number(v) if num[i] else t
                if k == k:  # not NaN
                    if mn[i] is None or k < mn[i]: mn[i] = k
                    if mx[i] is None or k > mx[i]: mx[i] = k
                    if num[i]: tot[i] += float(k)
                d = counts[i]
                if t in d: d[t] += 1
                elif len(d) < 50000: d[t] = 1
                else: over[i] = True
        out = []
        for i, c in enumerate(self.columns):
            filled = total - nulls[i]
            top = sorted(counts[i].items(), key=lambda kv: -kv[1])[:5]
            out.append({"name": c["name"], "type": c["type"], "nulls": nulls[i], "distinct": len(counts[i]),
                        "distinctMore": over[i], "min": None if mn[i] is None else cell_text(mn[i])[:80],
                        "max": None if mx[i] is None else cell_text(mx[i])[:80],
                        "sum": tot[i] if num[i] and filled else None,
                        "avg": tot[i] / filled if num[i] and filled else None,
                        "top": [[k[:80], v] for k, v in top] if top and top[0][1] > 1 else []})
        return {"rows": total, "columns": out}

    def dispose(self):
        self.stop.set()
        try:
            os.remove(self.path)
        except OSError:
            pass


def is_numeric(t):
    return bool(re.match(r"(tinyint|smallint|integer|bigint|double|real|decimal)", t or ""))


def to_number(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    try:
        from decimal import Decimal
        return Decimal(v) if v not in ("NaN", "Infinity", "-Infinity") else float(v)
    except Exception:
        return float("nan")


def cell_text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def js_safe(v):
    # JavaScript rounds integers above 2^53, which corrupts long transaction ids.
    if isinstance(v, int) and not isinstance(v, bool) and abs(v) > 9007199254740991:
        return str(v)
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v
