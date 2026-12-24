"""MCP server (stdio) so Claude Desktop and Claude Code can work in the open window."""
import json, sys, urllib.error, urllib.request

from .brand import NAME, SLUG, VERSION
from .store import HOME

S = {"type": "string"}
TOOLS = [
    ("list_tabs", f"List the query tabs open in {NAME}, with their SQL. The active tab is marked.", {}, []),
    ("propose_edit", "Show a new version of a tab's SQL as a diff for the user to accept or reject. Send the complete SQL, not a fragment.",
     {"sql": S, "tab": {**S, "description": "Tab id from list_tabs. Defaults to the active tab."}, "note": {**S, "description": "One line on what changed."}}, ["sql"]),
    ("open_tab", "Open a new tab with this SQL. Does not run it.", {"sql": S, "title": S}, ["sql"]),
    ("run_query", "Ask the user to approve running one SQL statement, then run it. Returns a run id; read it with get_run.", {"sql": S, "title": S}, ["sql"]),
    ("get_run", "Status, statistics, error and columns of a run. Result rows are included only if the user allows it in Settings.", {"run": S}, ["run"]),
    ("describe_table", "Column names and types of a table, plus the columns, filters and joins this user usually uses with it.", {"table": {**S, "description": "catalog.schema.table"}}, ["table"]),
    ("list_tables", "Tables in a schema, optionally containing some text.", {"schema": {**S, "description": "catalog.schema"}, "contains": S}, ["schema"]),
    ("search_query_base", "Search the user's past queries, saved queries and Google Sheets query base.", {"text": S}, ["text"]),
    ("add_to_query_base", "Save queries to the user's query base so the editor learns from them.",
     {"source": {**S, "description": "Name for this group, e.g. the sheet's name. Replaces an earlier group with the same name."},
      "queries": {"type": "array", "items": {"type": "object", "properties": {"title": S, "sql": S}, "required": ["title", "sql"]}}}, ["source", "queries"]),
]


def call(tool, args):
    try:
        info = json.loads((HOME / "server.json").read_text())
        req = urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/bridge", json.dumps({"tool": tool, "args": args}).encode(),
                                     {"Content-Type": "application/json", "X-Studio-Token": info["token"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read() or b"{}").get("error", str(e))}
    except (OSError, ValueError):
        return {"error": f"{NAME} isn't running. Ask the user to open it (start.bat), then try again."}


def main():
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", newline="\n", closefd=False)
    for line in open(sys.stdin.fileno(), encoding="utf-8", closefd=False):
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        method, p, res, err = m.get("method"), m.get("params") or {}, None, None
        if method == "initialize":
            res = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                   "serverInfo": {"name": SLUG, "version": VERSION},
                   "instructions": f"Works on the user's open {NAME} window. Call list_tabs first. Propose edits with propose_edit; the user accepts them in the app."}
        elif method == "tools/list":
            res = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": pr, "required": rq}} for n, d, pr, rq in TOOLS]}
        elif method == "tools/call":
            r = call(p.get("name"), p.get("arguments") or {})
            res = {"content": [{"type": "text", "text": json.dumps(r, ensure_ascii=False, indent=1)}], "isError": "error" in r}
        elif method == "ping":
            res = {}
        else:
            err = {"code": -32601, "message": "Method not found"}
        out.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], **({"error": err} if err else {"result": res})}, ensure_ascii=False) + "\n")
        out.flush()
