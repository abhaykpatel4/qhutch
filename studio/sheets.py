"""Query base sources: Google Sheets (link-shared or signed in) and local .xlsx / .csv / .sql files."""
import base64, csv, hashlib, io, json, re, secrets, time, urllib.error, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET

from .suggest import looks_like_sql
from .trino import Http

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://sheets.googleapis.com/v4/spreadsheets/"
EXPORT = "https://docs.google.com/spreadsheets/d/"
READ = "https://www.googleapis.com/auth/spreadsheets.readonly"
WRITE = "https://www.googleapis.com/auth/spreadsheets"  # asked for only when you first add a query or put a result in a sheet
MAX_FILE = 60_000_000


class SourceError(Exception):
    pass


def sheet_id(url):
    m = re.search(r"/spreadsheets/d/([\w-]{20,})", url or "") or re.fullmatch(r"\s*([\w-]{20,})\s*", url or "")
    if not m:
        raise SourceError("That isn't a Google Sheets link. Copy it from the browser's address bar.")
    return m[1]


SPARK = re.compile(r"get_json_object|%%|\bas\s+string\b|date_sub\(|datediff\(", re.I)
TRINO = re.compile(r"json_extract|\bas\s+varchar|approx_distinct|\bhive\.|\"hive\"|date_diff\(|date_add\('", re.I)


def is_spark(sql):
    """Spark versions of a query sit beside the Trino ones in some sheets, in any column. Judge the cell."""
    return bool(SPARK.search(sql)) and not TRINO.search(sql)


# --- pulling queries out of a grid
def from_grid(name, rows, sql_col="", title_col=""):
    """Find the SQL cells. Without a chosen column, any cell that reads like SQL counts."""
    head = [str(c or "").strip().lower() for c in (rows[0] if rows else [])]

    def pick(c):
        c = (c or "").strip().lower()
        if not c:
            return None
        if c in head:
            return head.index(c)
        if re.fullmatch(r"[a-z]{1,2}", c):
            n = 0
            for ch in c:
                n = n * 26 + ord(ch) - 96
            return n - 1
        return -1

    si, ti, out = pick(sql_col), pick(title_col), []
    if si == -1:
        raise SourceError(f'No column called "{sql_col}" in {name}. Use its header text or its letter.')
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if (si is None or c == si) and looks_like_sql(v) and not is_spark(v):
                title = ""
                if ti is not None and 0 <= ti < len(row):
                    title = str(row[ti] or "").strip()
                if not title:
                    near = [str(x).strip() for x in row[:c][::-1] if x and not looks_like_sql(x) and re.search(r"[A-Za-z]{3}", str(x))]
                    title = near[0] if near else f"{name}, row {r + 1}"
                for part in split_sql(v):
                    if looks_like_sql(part):
                        out.append((title.split("\n")[0][:120], part.strip()))
    return out


def read_xlsx(data):
    """{tab name: rows}. Reads cell text only."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    tabs = {}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        if sum(i.file_size for i in z.infolist()) > 800_000_000:
            raise SourceError("That workbook is too large to index.")
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for p in ([si] + si.findall("m:r", ns)) for t in p.findall("m:t", ns)))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        for s in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", ns):
            target = rels[s.get(R)].lstrip("/")
            rows = []
            path = target if target.startswith("xl/") else "xl/" + target
            for row in ET.fromstring(z.read(path)).iter("{%s}row" % ns["m"]):
                cells = []
                for c in row.findall("m:c", ns):
                    n = 0
                    for ch in re.match(r"[A-Z]*", c.get("r") or "")[0]:
                        n = n * 26 + ord(ch) - 64
                    while n and len(cells) < n - 1:
                        cells.append("")
                    v = c.find("m:v", ns)
                    if c.get("t") == "s" and v is not None:
                        cells.append(shared[int(v.text)])
                    elif c.get("t") == "inlineStr":
                        cells.append("".join(t.text or "" for t in c.iter("{%s}t" % ns["m"])))
                    else:
                        cells.append(v.text if v is not None and v.text else "")
                rows.append(cells)
            tabs[s.get("name")] = rows
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        raise SourceError("That file isn't a readable .xlsx workbook.")
    return tabs


def from_file(name, data, sql_col="", title_col=""):
    low = name.lower()
    if low.endswith((".xlsx", ".xlsm")):
        return [q for tab, rows in read_xlsx(data).items() for q in from_grid(tab, rows, sql_col, title_col)]
    text = data.decode("utf-8-sig", "replace")
    if low.endswith((".csv", ".tsv")):
        csv.field_size_limit(10_000_000)
        return from_grid(name, list(csv.reader(io.StringIO(text), delimiter="\t" if low.endswith(".tsv") else ",")), sql_col, title_col)
    parts = [p.strip() for p in split_sql(text)]
    out = []
    for i, p in enumerate(p for p in parts if looks_like_sql(p)):
        m = re.match(r"\s*--+\s*(\S[^\n]*)", p)
        out.append(((m[1] if m else f"{name} #{i + 1}")[:120], p))
    return out


def split_sql(text):
    from .suggest import TOKEN
    out, start = [], 0
    for m in TOKEN.finditer(text):
        if m.group() == ";":
            out.append(text[start:m.start()])
            start = m.end()
    return out + [text[start:]]


# --- Google
class Google:
    def __init__(self, store):
        self.store, self.pending = store, {}
        self.http = Http()

    def signed_in(self):
        return bool(self.store.secret_get("google:refresh"))

    def can_write(self):
        return self.signed_in() and WRITE in (self.store.get("googleScope") or "").split()

    def start(self, redirect, write=False):
        cid = self.store.settings()["googleClientId"]
        if not cid:
            raise SourceError("Add a Google client ID first.")
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self.pending = {state: (verifier, redirect, time.time())}
        ch = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": WRITE if write else READ, "state": state,
            "code_challenge": ch, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})

    def finish(self, state, code):
        verifier, redirect, ts = self.pending.pop(state, (None, None, 0))
        if not verifier or time.time() - ts > 900:
            raise SourceError("This sign-in link has expired. Start again from Settings.")
        d = self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": verifier})
        if d.get("refresh_token"):
            self.store.secret_set("google:refresh", d["refresh_token"])
        self.store.put("googleScope", d.get("scope", ""))
        self.access = (d["access_token"], time.time() + d.get("expires_in", 3600) - 60)

    access = (None, 0)

    def _token(self, form):
        form.update(client_id=self.store.settings()["googleClientId"], client_secret=self.store.secret_get("google:secret") or "")
        st, _, body = self.http.request("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                                        urllib.parse.urlencode(form).encode())
        d = json.loads(body or b"{}")
        if st != 200:
            if d.get("error") == "invalid_grant":
                self.store.secret_set("google:refresh", None)
                raise SourceError("Your Google sign-in has expired. Sign in again.")
            raise SourceError("Google refused the sign-in: " + str(d.get("error_description") or d.get("error") or st))
        return d

    def token(self):
        if self.access[1] < time.time():
            r = self.store.secret_get("google:refresh")
            if not r:
                raise SourceError("Sign in with Google first.")
            d = self._token({"grant_type": "refresh_token", "refresh_token": r})
            self.access = (d["access_token"], time.time() + d.get("expires_in", 3600) - 60)
        return self.access[0]

    def _get(self, path):
        return self.call("GET", path)

    def call(self, method, path, data=None):
        head = {"Authorization": "Bearer " + self.token()}
        if data is None:
            st, _, body = self.http.request(method, API + path, head)
        else:  # a new connection each time: a reused one may retry, and add the row twice
            st, _, body = Http().request(method, (API + path).rstrip("/"), {**head, "Content-Type": "application/json"}, json.dumps(data).encode())
        try:
            d = json.loads(body or b"{}")
        except ValueError:  # an error page instead of an answer
            d = {}
        if st == 404:
            raise SourceError("Google can't find that sheet. Check the link.")
        if st == 403:
            raise SourceError("Google refused: " + d.get("error", {}).get("message", "no access to that sheet"))
        if st == 400:
            raise SourceError("Google refused: " + d.get("error", {}).get("message", "bad request")[:300])
        if st != 200:
            e = SourceError(f"Google answered {st}. Try again in a minute.")
            e.busy = st == 429 or st >= 500
            raise e
        return d

    def fetch(self, url, only=()):
        sid = sheet_id(url)
        if self.signed_in():
            tabs = [s["properties"]["title"] for s in self._get(sid + "?fields=sheets.properties(title,sheetType)")["sheets"]
                    if s["properties"].get("sheetType", "GRID") == "GRID"]
            tabs = [t for t in tabs if not only or t.lower() in only]
            if not tabs:
                return {}
            qs = urllib.parse.urlencode([("ranges", "'" + t.replace("'", "''") + "'") for t in tabs])
            got = self._get(f"{sid}/values:batchGet?{qs}")["valueRanges"]
            return {t: v.get("values", []) for t, v in zip(tabs, got)}
        # Not signed in: works when the sheet is shared as "anyone with the link".
        private = SourceError("This sheet is private. Sign in with Google below, or download it as .xlsx and import the file.")
        try:
            req = urllib.request.Request(f"{EXPORT}{sid}/export?format=xlsx", headers={"User-Agent": "Mozilla/5.0"})
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.http.ctx))
            with opener.open(req, timeout=60) as r:
                data = r.read(MAX_FILE)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise private
            raise SourceError("Google can't find that sheet. Check the link." if e.code == 404 else f"Google answered {e.code}.")
        except OSError as e:
            raise SourceError(f"Couldn't reach Google Sheets: {getattr(e, 'reason', e)}")
        if data[:2] != b"PK":
            raise private
        return {t: r for t, r in read_xlsx(data).items() if not only or t.lower() in only}


def sync(src, google):
    only = {t.strip().lower() for t in (src.get("tabs") or "").split(",") if t.strip()}
    grids = google.fetch(src["url"], only)
    if only and not grids:
        raise SourceError("None of those tabs exist in the sheet.")
    out = []
    for name, rows in grids.items():
        out += from_grid(name, rows, src.get("sqlCol"), src.get("titleCol"))
    return out
