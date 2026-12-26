"""Kept connections that died in the meantime: the first query must still work, and none may run twice. Run: python tests/test_connection.py"""
import os, socket, struct, sys, tempfile, threading, time
from pathlib import Path

os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.trino import Http

GOT = []  # every complete request the server saw
MODE = {"after": None}


def serve(s):
    while True:
        c, _ = s.accept()
        threading.Thread(target=talk, args=(c,), daemon=True).start()


def talk(c):
    f = c.makefile("rb")
    try:
        while True:
            line = f.readline()
            if not line:
                return
            n = 0
            while (h := f.readline()) not in (b"\r\n", b""):
                if h.lower().startswith(b"content-length:"):
                    n = int(h.split(b":")[1])
            GOT.append((line.split()[0].decode(), f.read(n).decode()))
            if MODE["after"] == "take it and vanish":
                MODE["after"] = None
                c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
                return
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            if MODE["after"] in ("close", "cut"):  # politely, or as a firewall does
                if MODE["after"] == "cut":
                    time.sleep(0.1)  # the answer has arrived by then
                    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
                return
    except OSError:
        pass
    finally:
        f.close(); c.close()


s = socket.create_server(("127.0.0.1", 0))
threading.Thread(target=serve, args=(s,), daemon=True).start()
URL = f"http://127.0.0.1:{s.getsockname()[1]}/v1/statement"

for how in ("close", "cut"):
    for method in ("POST", "GET"):
        h = Http(); GOT.clear(); MODE["after"] = how
        assert h.request("POST", URL, body=b"one")[2] == b"ok"
        time.sleep(0.3); MODE["after"] = None
        assert h.request(method, URL, body=b"two" if method == "POST" else None)[2] == b"ok", (how, method)
        assert len(GOT) == 2, (how, method, GOT)

# this computer's own security software aborts the kept connection: what the history showed as error 10053
class Aborted:
    def __init__(self, real): self.real = real
    def __getattr__(self, k): return getattr(self.real, k)
    def sendall(self, *a): raise ConnectionAbortedError(10053, "aborted by the software in your host machine")

h = Http(); GOT.clear()
h.request("GET", URL)
conn, since = h.idle[("http", "127.0.0.1", s.getsockname()[1])][0]
conn.sock = Aborted(conn.sock)
assert h.request("POST", URL, body=b"first query of the day")[2] == b"ok" and GOT == [("GET", ""), ("POST", "first query of the day")], GOT

# a quiet connection is not trusted with a query, a busy one is reused
h = Http(); h.request("GET", URL)
key = next(iter(h.idle)); c, _ = h.idle[key][0]
h.idle[key][0] = (c, time.time() - 10); h.request("POST", URL, body=b"x")
assert h.idle[key][0][0] is not c
c = h.idle[key][0][0]; h.request("GET", URL)
assert h.idle[key][0][0] is c

# the server took the query and then vanished: it may be running, so it is not sent again; a poll is
for method, times in (("POST", 1), ("GET", 2)):
    h = Http(); h.request("GET", URL); GOT.clear(); MODE["after"] = "take it and vanish"
    try:
        h.request(method, URL, body=b"insert" if method == "POST" else None); ok = True
    except (OSError, Exception): ok = False
    assert len(GOT) == times and ok == (method == "GET"), (method, GOT, ok)
# our own server: a browser dropping its connection leaves nothing in the log, a real error still does
import contextlib, io
from studio import server

quiet, handled = io.StringIO(), threading.Event()
class Watched(server.Server):
    def handle_error(self, *a):
        super().handle_error(*a); handled.set()

with contextlib.redirect_stderr(quiet):
    srv = Watched(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = socket.create_connection(srv.server_address)
    c.sendall(b"GET /pi")
    time.sleep(0.2)
    c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
    c.close()
    assert handled.wait(5) and quiet.getvalue() == "", quiet.getvalue()
    try: raise ValueError("a real one")
    except ValueError: srv.handle_error(None, ("x", 1))
    assert "a real one" in quiet.getvalue()
    srv.shutdown()
print("Connection checks passed")
