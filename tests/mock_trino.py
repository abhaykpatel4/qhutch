"""Tiny stand-in for Trino, for tests without the VPN. Usage: python tests/mock_trino.py PORT

Words in the SQL pick the behaviour: boom fails, slow takes about 10 s, big returns 200,000 rows, wide returns 120 columns.
"""
import itertools, json, re, sys, time, socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN, QUERIES, KILLED, IDS, MADE = {}, {}, set(), itertools.count(1), {}
COLS = [{"name": "id", "type": "bigint"}, {"name": "email", "type": "varchar"}, {"name": "amt", "type": "decimal(10,2)"}]
LISTS = {
    "show catalogs": ["hive", "system"],
    "show schemas": ["sales", "ops"],
    "show tables": ["orders", "users", "x"],
}
DESCRIBE = [["id", "bigint", "", "Transaction id"], ["email", "varchar", "", ""], ["amt", "decimal(10,2)", "", ""], ["status", "varchar", "", ""], ["dt", "date", "", ""]]
CITIES = ["Pune", "Delhi", "Agra", "Mumbai", "Chennai", "Kolkata", "Jaipur", "Surat", "Indore", None, "Bhopal", "Thiruvananthapuram East"]
FUNCTIONS = [["count", "bigint", "T", "aggregate", True, "Counts the non-null values"], ["date_diff", "bigint", "varchar, date, date", "scalar", True, "Difference of the given dates in the given unit"]]


def text_cols(*names):
    return [{"name": n, "type": "varchar"} for n in names]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def send(self, d, extra=()):
        b = json.dumps(d).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def page(self, qid, n):
        sql = QUERIES[qid]
        low = sql.lower().strip()
        pages = 25 if "slow" in low else 40 if "big" in low else 4
        if "slow" in low: time.sleep(0.4)
        d = {"id": qid, "infoUri": f"http://{self.headers['Host']}/ui/query.html?{qid}",
             "stats": {"state": "RUNNING" if n < pages else "FINISHED", "totalSplits": pages, "completedSplits": n, "runningSplits": int(n < pages), "processedRows": n * 10, "processedBytes": n * 1048576,
                       "cpuTimeMillis": n * 120, "peakMemoryBytes": 5 << 20, "rootStage": {"stageId": "0", "state": "RUNNING", "nodes": 1, "totalSplits": pages, "completedSplits": n, "subStages": []}}}
        lookup = next((v for k, v in LISTS.items() if low.startswith(k)), None)
        if lookup: return {**d, "columns": text_cols("name"), "data": [[x] for x in lookup]}
        t = re.match(r'(describe|create table|insert into) ("\w+"\."\w+"\."(?:mine|full|narrow)")', low)
        if t:  # tables that start out missing, except "narrow"
            name, err = t[2], lambda m, n: {**d, "error": {"message": m, "errorName": n}}
            if n == 0 and t[1] == "create table":
                MADE[name] = [[c, ty] for c, ty in re.findall(r'"(\w+)" (\w+)', sql[sql.index("("):])]
            if '"narrow"' in name:
                MADE[name] = [["n", "bigint"], ["sql_text", "varchar(20)"], ["created_at", "timestamp(3)"]]
            if name not in MADE: return err("line 1:1: Table 'x' does not exist", "TABLE_NOT_FOUND")
            if t[1] == "describe": return {**d, "columns": text_cols("Column", "Type", "Extra", "Comment"), "data": [[c, ty, "", ""] for c, ty in MADE[name]] if n == 0 else []}
            if "no space left" in low: return err("No space left", "GENERIC_INTERNAL_ERROR")
            if n == 0: SEEN.setdefault("did", []).append(sql)
            return {**d, "updateType": t[1].upper(), "updateCount": 1}
        if low.startswith("describe"): return {**d, "columns": text_cols("Column", "Type", "Extra", "Comment"), "data": DESCRIBE}
        if low.startswith("show functions"): return {**d, "columns": text_cols("Function", "Return", "Args", "Type", "Det", "Desc"), "data": FUNCTIONS}
        if "version()" in low: return {**d, "columns": text_cols("v", "u"), "data": [["475", "me"]]}
        if low.startswith(("use ", "drop ", "create ")): return {**d, "updateType": low.split()[0].upper()}
        if qid in KILLED:
            return {**d, "error": {"message": "Query was canceled", "errorName": "USER_CANCELED"}}
        if "boom" in sql:
            line = sql[:sql.index("boom")].count("\n") + 1
            col = sql.index("boom") - (sql.rfind("\n", 0, sql.index("boom")) + 1) + 1
            return {**d, "error": {"message": f"line {line}:{col}: Column 'boom' cannot be resolved", "errorName": "COLUMN_NOT_FOUND",
                                   "errorLocation": {"lineNumber": line, "columnNumber": col}}}
        if n:
            size = 5000 if "big" in low else 10
            d["columns"] = COLS
            d["data"] = [[9007199254740993 + n * size + i, None if i == 3 else f"u{i}@shop", f"{n * size + i}.50"] for i in range(size)]
            if "shop" in low:  # something worth a pivot: 5,000 orders in 2026
                d["columns"] = [{"name": n, "type": t} for n, t in (("dt", "date"), ("city", "varchar"), ("status", "varchar"), ("order_id", "bigint"), ("amount", "decimal(12,2)"), ("score", "double"))]
                d["data"] = [[f"2026-{k % 12 + 1:02d}-{k % 27 + 1:02d}", CITIES[k * k % 23 % len(CITIES)], ("paid", "failed", "refunded")[(k % 10 > 6) + (k % 10 > 8)], 9007199254740993 + k,
                              f"{(k * 37 % 900 + 100) * (-1 if k % 10 > 8 else 1)}.{k % 100:02d}", k % 7 / 2] for k in range(n * 1000, n * 1000 + 1000)]
            if "wide" in low:
                d["columns"] = [{"name": f"col_{i}", "type": "integer"} for i in range(120)]
                d["data"] = [[r * i for i in range(120)] for r in range(size)]
        if n < pages:
            d["nextUri"] = f"http://{self.headers['Host']}/v1/statement/{qid}/{n + 1}"
        return d

    def do_POST(self):
        sql = self.rfile.read(int(self.headers["Content-Length"])).decode()
        qid = f"20261224_000000_{next(IDS):05d}_mock"
        QUERIES[qid] = sql
        if self.headers.get("Authorization") == "Bearer wrong":
            SEEN["rejected"] = SEEN.get("rejected", 0) + 1
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers()
            return
        if self.headers.get("X-Trino-User") == "sso" and self.headers.get("Authorization") != "Bearer good":
            SEEN["polls"] = 0
            self.send_response(401); self.send_header("Content-Length", "0")
            self.send_header("WWW-Authenticate", 'Basic realm="Trino"')
            self.send_header("WWW-Authenticate", f'Bearer x_redirect_server="https://login.invalid/start", x_token_server="http://{self.headers["Host"]}/token"')
            self.end_headers()
            return
        SEEN.update(sql=sql, headers=dict(self.headers))
        use = re.match(r"use\s+(\w+)\.(\w+)", sql, re.I)
        self.send(self.page(qid, 0), [("X-Trino-Set-Catalog", use[1]), ("X-Trino-Set-Schema", use[2])] if use else ())

    def do_GET(self):
        if self.path == "/token":  # the person takes a moment to sign in
            SEEN["polls"] += 1
            return self.send({"token": "good"} if SEEN["polls"] > 4 else {"nextUri": f"http://{self.headers['Host']}/token"})
        self.send({**SEEN["headers"], "rejected": SEEN.get("rejected", 0), "killed": sorted(KILLED), "did": SEEN.get("did", [])} if self.path == "/seen" else self.page(*(lambda p: (p[-2], int(p[-1])))(self.path.split("/"))))

    def do_DELETE(self):
        KILLED.add(self.path.split("/")[-2])
        self.send_response(204); self.send_header("Content-Length", "0"); self.end_headers()


class Server(ThreadingHTTPServer):
    def server_bind(self):  # no name lookup, which is slow on a Mac
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    Server(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
