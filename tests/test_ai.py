"""Other AIs in the side panel, against a stand-in. Run: python tests/test_ai.py"""
import json, os, sys, tempfile, threading, time, urllib.parse
from pathlib import Path

home = os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
import fake_ai
from studio import ai
from studio.store import Store

srv = fake_ai.Server(("127.0.0.1", 0), fake_ai.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base, st, SEEN = f"http://127.0.0.1:{srv.server_port}", Store(), fake_ai.SEEN
used = []


def tool(name, args):
    used.append((name, args))
    return {"columns": ["id"]}


def ask(pid, q, session=None, wait=True):
    SEEN.clear(); used.clear()
    c = ai.Chat(q, st, pid, tool, session)
    for _ in range(200 if wait else 0):
        if c.done: break
        time.sleep(0.05)
    assert c.done or not wait, "no answer"
    return c


# addresses: nothing is sent in the open
for bad in ("http://ai.example.com/v1", "http:" + "//8.8.8.8/v1", "ftp://x", "https://user:pw@ai.example.com/v1", "https://ai.example.com/v1?key=1", "ai.example.com"):
    try: ai.check_url(bad); raise SystemExit("allowed " + bad)
    except ai.AiError: pass
for ok in ("https://ai.example.com/v1/", "http://localhost:1234/v1", "http://127.0.0.1:1/v1", "http://192.168.1.4:8000/v1"): ai.check_url(ok)

# not connected yet
assert ask("openai", "hi").login and "add a key" in ask("openai", "hi").error and not SEEN
ai.setup(st, {"id": "openai", "url": base + "/v1", "key": " good-key\n"})
assert "Choose a model" in ask("openai", "hi").error
assert ai.models(st, "openai") == ["big", "small"]
ai.setup(st, {"id": "openai", "model": "big", "use": True})
me = next(p for p in ai.public(st) if p["id"] == "openai")
assert me["hasKey"] and me["model"] == "big" and not me["rows"] and "good-key" not in json.dumps(ai.public(st)) and st.settings()["ai"] == "openai"
if sys.platform == "win32":
    assert b"good-key" not in Path(home, "studio.db").read_bytes(), "the key is stored in clear"

# a plain answer, then a second question that carries the first
a = ask("openai", "hi")
assert a.text == "Here it is.\n" + fake_ai.SQL and not a.error and SEEN[0]["headers"]["authorization"] == "Bearer good-key", (a.text, a.error)
b = ask("openai", "again", a.session)
assert b.session == a.session and [m["role"] for m in SEEN[0]["body"]["messages"]] == ["system", "user", "assistant", "user"]
assert ask("openai", "whole").text == "In one piece"

# tools: a good call runs, a wrong or unknown one is answered with what is wrong, and extras go back unchanged
a = ask("openai", "tools please")
assert used == [("describe_table", {"table": "hive.sales.orders"})] and a.tools == ["describe_table"] and a.text.startswith("Looking. \n\nHere it is."), (used, a.text, a.error)
msgs = SEEN[1]["body"]["messages"]
assert msgs[2]["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig"}} and [m.get("tool_call_id") for m in msgs[3:]] == ["a", "b", "c"]
assert "columns" in msgs[3]["content"] and "sql is missing" in msgs[4]["content"] and "INVALID_JSON" in msgs[5]["content"]
a = ask("openai", "notools here")
assert a.text.startswith("Here") and "tools" in SEEN[0]["body"] and "tools" not in SEEN[1]["body"]

# errors are plain, never show the key, and don't spoil the conversation
a = ask("openai", "hi"); s = a.session
b = ask("openai", "limit", s)
assert "limiting your requests" in b.error and not b.login
assert not ask("openai", "fine now", s).error and [m["role"] for m in SEEN[0]["body"]["messages"]] == ["system", "user", "assistant", "user"]
assert "307" in ask("openai", "redirect").error and len(SEEN) == 1  # not followed, so the key stays here
ai.setup(st, {"id": "openai", "key": "secret-wrong"})
b = ask("openai", "hi")
assert b.login and "did not accept the key" in b.error and "secret-wrong" not in b.error, b.error
ai.setup(st, {"id": "openai", "key": "good-key"})

# stopping ends it at once
c = ask("openai", "slow", wait=False)
while not c.text: time.sleep(0.02)
t = time.time(); c.stop()
assert c.done and c.error == "Stopped." and time.time() - t < 0.5
n = len(c.text); time.sleep(0.4); assert len(c.text) <= n + 8

# a key never goes to another address
ai.setup(st, {"id": "openai", "url": base + "/other"})
assert not st.secret_get("ai:openai")
ai.setup(st, {"id": "openai", "rows": True}); s = st.settings()
assert ai.rows_allowed(s, "openai") and not ai.rows_allowed(s, "gemini") and ai.rows_allowed(s, "claude")

# the Claude API: its own format, thinking kept as it came, broken tool input not run
ai.setup(st, {"id": "anthropic", "url": base + "/claude", "key": "good-key"})
a = ask("anthropic", "tools please")
assert used == [("describe_table", {"table": "hive.sales.orders"})] and a.text == "Looking.\n\nHere it is.\n" + fake_ai.SQL, (used, a.text, a.error)
h, first, second = SEEN[0]["headers"], SEEN[0]["body"], SEEN[1]["body"]
assert h["x-api-key"] == "good-key" and "authorization" not in h and first["model"] == "claude-opus-5-6" and "temperature" not in first
assert second["messages"][1]["content"][0] == {"type": "thinking", "thinking": "hm", "signature": "SIG"}
r = second["messages"][2]["content"]
assert [x["tool_use_id"] for x in r] == ["t1", "t2"] and "is_error" not in r[0] and r[1]["is_error"] and second["messages"][:1] == first["messages"][:1]
assert "declined" in ask("anthropic", "refuse").error

# another AI starts its own conversation
b = ask("anthropic", "hi", c.session)
assert b.session != c.session and len(SEEN[0]["body"]["messages"]) == 1

# nothing running on this computer
ai.setup(st, {"id": "ollama", "url": "http://127.0.0.1:9/v1", "model": "x"})
assert "isn't running" in ask("ollama", "hi").error

# signing in to OpenRouter
s = ai.SignIn(st)
u = urllib.parse.urlsplit(s.start(8765)); q = dict(urllib.parse.parse_qsl(u.query))
assert u.netloc == "openrouter.ai" and q["callback_url"] == "http://localhost:8765/oauth/openrouter/callback" and q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43
for state, code in (("forged", "x"), (q["state"], ""), (q["state"], "x")):  # wrong, denied, and used a second time
    try: s.finish(state, code); raise SystemExit("accepted a bad sign-in")
    except ai.AiError: assert not st.secret_get("ai:openrouter")
print("AI checks passed")
