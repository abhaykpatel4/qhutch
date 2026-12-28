"""Other AIs for the side panel, next to Claude Code (claude.py): the Claude API with a key, and any service that
speaks OpenAI's chat format, in the cloud or on this computer.

Keys go through Store.secret_set and only ever to the address they were saved for. The AI gets the same tools as Claude
(bridge.py): every edit is a diff to accept, and every run needs the user's approval."""
import base64, hashlib, ipaddress, json, secrets, socket, threading, time, urllib.parse
from collections import OrderedDict

from .brand import NAME, SLUG
from .bridge import TOOLS
from .claude import SYSTEM
from .trino import Http

# kind: how to talk to it. key: "yes", "no" or "maybe". keys: where to get one.
PROVIDERS = [
    {"id": "claude", "name": "Claude", "label": "Claude, with your Claude plan (sign in)", "kind": "claude-code"},
    {"id": "anthropic", "name": "Claude", "label": "Claude, with an API key", "kind": "anthropic", "url": "https://api.anthropic.com/v1", "key": "yes", "keys": "https://platform.claude.com/settings/keys", "model": "claude-opus-5-6"},
    {"id": "openrouter", "name": "OpenRouter", "label": "OpenRouter: GPT, Gemini, Claude and more (sign in or key)", "kind": "openai", "url": "https://openrouter.ai/api/v1", "key": "yes", "keys": "https://openrouter.ai/settings/keys", "signin": True},
    {"id": "openai", "name": "OpenAI", "label": "OpenAI (API key)", "kind": "openai", "url": "https://api.openai.com/v1", "key": "yes", "keys": "https://platform.openai.com/api-keys"},
    {"id": "gemini", "name": "Gemini", "label": "Google Gemini (API key)", "kind": "openai", "url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "yes", "keys": "https://aistudio.google.com/apikey"},
    {"id": "groq", "name": "Groq", "label": "Groq (API key)", "kind": "openai", "url": "https://api.groq.com/openai/v1", "key": "yes", "keys": "https://console.groq.com/keys"},
    {"id": "mistral", "name": "Mistral", "label": "Mistral (API key)", "kind": "openai", "url": "https://api.mistral.ai/v1", "key": "yes", "keys": "https://console.mistral.ai/api-keys"},
    {"id": "deepseek", "name": "DeepSeek", "label": "DeepSeek (API key)", "kind": "openai", "url": "https://api.deepseek.com/v1", "key": "yes", "keys": "https://platform.deepseek.com/api_keys"},
    {"id": "ollama", "name": "Ollama", "label": "Ollama, on this computer (no key)", "kind": "openai", "url": "http://127.0.0.1:11434/v1", "key": "no", "local": True},
    {"id": "lmstudio", "name": "LM Studio", "label": "LM Studio, on this computer (no key)", "kind": "openai", "url": "http://127.0.0.1:1234/v1", "key": "no", "local": True},
    {"id": "custom", "name": "Your AI", "label": "Another address, such as a company AI gateway", "kind": "openai", "url": "", "key": "maybe"},
]
BY_ID = {p["id"]: p for p in PROVIDERS}
ROUNDS, MAX_HISTORY, MAX_RESULT = 16, 900_000, 60_000


class AiError(Exception):
    def __init__(self, text, login=False, status=None):
        super().__init__(text)
        self.login, self.status = login, status


def config(store, pid):
    p, s = BY_ID.get(pid), store.settings()
    if not p:
        raise AiError("Choose an AI in Settings, AI & MCP.")
    url = (s["aiUrls"].get(pid) or p.get("url", "")).rstrip("/")
    return {**p, "url": url, "model": s["aiModels"].get(pid) or p.get("model", ""), "secret": store.secret_get("ai:" + pid), "rows": rows_allowed(s, pid)}


def rows_allowed(s, pid):
    """Result rows leave this computer only when switched on, separately for each AI."""
    return bool(s["claudeReadsRows"] if pid == "claude" else s["aiRows"].get(pid))


def public(store):
    s = store.settings()
    return [{**{k: p.get(k) for k in ("id", "name", "label", "kind", "key", "keys", "signin", "local")}, "url": s["aiUrls"].get(p["id"]) or p.get("url", ""),
             "model": s["aiModels"].get(p["id"]) or p.get("model", ""), "hasKey": bool(store.secret_get("ai:" + p["id"])), "rows": rows_allowed(s, p["id"])} for p in PROVIDERS]


def check_url(url):
    """https, or plain http only to this computer or a private network, so that a key or query is never sent in the open."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.query or u.fragment:
        raise AiError("Enter the address as https://…, without a user name or a question mark.")
    if u.scheme == "http" and u.hostname != "localhost":
        try:
            ok = ipaddress.ip_address(u.hostname).is_private
        except ValueError:
            ok = False
        if not ok:
            raise AiError("Use an https address. Plain http is allowed only for this computer or a private network.")
    return url.rstrip("/")


def setup(store, b):
    with store.lock:  # two changes at once must not undo each other
        _setup(store, b)


def _setup(store, b):
    pid = b["id"]
    p = BY_ID.get(pid)
    if not p:
        raise AiError("Unknown AI.")
    s, patch = store.settings(), {}
    if "url" in b and pid != "claude":
        url = check_url(b["url"].strip()) if b["url"].strip() else ""
        if url != (s["aiUrls"].get(pid) or p.get("url", "")):
            patch["aiUrls"] = {**s["aiUrls"], pid: url}
            store.secret_set("ai:" + pid, None)  # never send a key to a different address
    if "key" in b and pid != "claude":
        store.secret_set("ai:" + pid, "".join(b["key"].split()) or None)
    if "model" in b:
        patch.update({"claudeModel": b["model"].strip()} if pid == "claude" else {"aiModels": {**s["aiModels"], pid: b["model"].strip()}})
    if "rows" in b:
        patch.update({"claudeReadsRows": bool(b["rows"])} if pid == "claude" else {"aiRows": {**s["aiRows"], pid: bool(b["rows"])}})
    if b.get("use"):
        patch["ai"] = pid
    store.save_settings(patch)


# --- requests
def headers(c):
    h = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if c["kind"] == "anthropic":
        return {**h, "x-api-key": c["secret"] or "", "anthropic-version": "2026-10-21"}
    if c["secret"]:
        h["Authorization"] = "Bearer " + c["secret"]
        if (urllib.parse.urlsplit(c["url"]).hostname or "").endswith(".azure.com"):
            h["api-key"] = c["secret"]
    if c["id"] == "openrouter":
        h["X-Title"] = NAME
    return h


def explain(c, status, body):
    try:
        d = json.loads(body)
        d = d[0] if isinstance(d, list) and d else d
        e = d.get("error", d) if isinstance(d, dict) else d
        text = (e.get("message") or e.get("detail") or e.get("type") or "") if isinstance(e, dict) else str(e)
    except ValueError:
        text = ""
    text = str(text).replace(c["secret"] or "\0", "…")[:400]
    if status in (401, 403) or (status == 400 and "api key" in text.lower()):  # Gemini says 400
        return AiError(f"{c['name']} did not accept the key. {text}".strip(), True, status)
    if status == 402:
        return AiError(f"Your {c['name']} account has no credit left. {text}".strip(), False, status)
    if status == 429:
        return AiError(f"{c['name']} is limiting your requests, or your credit has run out. {text}".strip(), False, status)
    return AiError(f"{c['name']} answered {status}. {text}".strip(), False, status)


def reach(c, e):
    if c.get("local"):
        return AiError(f"{c['name']} isn't running on this computer. Start it, then try again.")
    return AiError(f"Couldn't reach {c['name']} ({type(e).__name__}). Check your internet connection, VPN or the address in Settings, AI & MCP.")


def stream(http, c, path, body, chat):
    """POST and yield each JSON event. Redirects are not followed, so the key stays with this address."""
    u = urllib.parse.urlsplit(check_url(c["url"]) + path)
    conn = http._connect(u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80), 300)
    try:
        try:
            conn.request("POST", u.geturl() if getattr(conn, "via_proxy", False) else u.path, json.dumps(body).encode(), headers(c))
            chat.sock = conn.sock
            r = conn.getresponse()
        except OSError as e:
            raise reach(c, e)
        if r.status != 200:
            raise explain(c, r.status, r.read(50000))
        if "event-stream" not in (r.getheader("Content-Type") or ""):  # some gateways answer in one piece
            yield json.loads(r.read())
            return
        for line in r:
            if chat.stopped:
                return
            if line.startswith(b"data:"):
                data = line[5:].strip()
                if data == b"[DONE]":
                    return
                if data:
                    yield json.loads(data)
    finally:
        chat.sock = None
        conn.close()


def models(store, pid):
    c = config(store, pid)
    if c["key"] == "yes" and not c["secret"]:
        raise AiError("Add a key first.", True)
    try:
        st, _, body = Http().request("GET", check_url(c["url"]) + "/models" + ("?limit=1000" if c["kind"] == "anthropic" else ""), headers(c), timeout=20)
    except OSError as e:
        raise reach(c, e)
    if st != 200:
        raise explain(c, st, body)
    d = json.loads(body)
    names = [str(m.get("id") or m.get("name")) for m in (d.get("data") or d.get("models") or [])]
    return sorted({n.removeprefix("models/") for n in names if n}, key=str.casefold)


# --- signing in to OpenRouter, with PKCE
class SignIn:
    def __init__(self, store):
        self.store, self.waiting = store, {}

    def start(self, port):
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self.waiting = {state: (verifier, time.time())}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        return "https://openrouter.ai/auth?" + urllib.parse.urlencode({
            "callback_url": f"http://localhost:{port}/oauth/openrouter/callback", "code_challenge": challenge, "code_challenge_method": "S256",
            "key_label": NAME, "state": state})

    def finish(self, state, code):
        verifier, at = self.waiting.pop(state or "", (None, 0))
        if not verifier or time.time() - at > 600 or not code:
            raise AiError("That sign-in was cancelled or has expired. Start it again from Settings, AI & MCP.")
        try:
            st, _, body = Http().request("POST", BY_ID["openrouter"]["url"] + "/auth/keys", {"Content-Type": "application/json"},
                                         json.dumps({"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}).encode(), timeout=30)
            key = json.loads(body).get("key") if st == 200 else None
        except (OSError, ValueError):
            key = None
        if not key:
            raise AiError("OpenRouter did not complete the sign-in. Try again.")
        self.store.secret_set("ai:openrouter", key)


# --- a conversation
SESSIONS = OrderedDict()  # id: (AI, messages); kept in memory only


def valid(name, args):
    """The model's arguments against the tool's own schema. Returns what is wrong, or None."""
    t = next((t for t in TOOLS if t[0] == name), None)
    if not t:
        return "Unknown tool."
    if not isinstance(args, dict):
        return "The arguments must be a JSON object."
    kinds = {"string": str, "array": list}
    for k in t[3]:
        if k not in args:
            return f"{k} is missing."
    for k, v in args.items():
        want = kinds.get(t[2].get(k, {}).get("type"))
        if want and v is not None and not isinstance(v, want):
            return f"{k} must be a {t[2][k]['type']}."


class Chat:
    """One question. Has the same fields as claude.Chat: text streams in, tools lists what was looked up."""

    def __init__(self, prompt, store, pid, use_tool, session=None):
        self.text, self.done, self.error, self.session, self.tools = "", False, None, session, []
        self.stopped, self.login, self.sock = False, False, None
        self.use_tool = use_tool
        threading.Thread(target=self._run, args=(prompt, store, pid), daemon=True).start()

    def stop(self):
        self.stopped = True
        s = self.sock
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.error, self.done = "Stopped.", True

    def _run(self, prompt, store, pid):
        history, before = None, 0
        try:
            c = config(store, pid)
            if c["key"] == "yes" and not c["secret"]:
                raise AiError(f"Connect {c['name']} first: add a key in Settings, AI & MCP.", True)
            if not c["model"]:
                raise AiError("Choose a model in Settings, AI & MCP.", True)
            was = SESSIONS.get(self.session)
            if not was or was[0] != pid:
                self.session = secrets.token_hex(8)
                SESSIONS[self.session] = (pid, [])
                while len(SESSIONS) > 20:
                    SESSIONS.popitem(last=False)
            history = SESSIONS[self.session][1]
            before = len(history)
            if len(json.dumps(history)) > MAX_HISTORY:
                raise AiError("This conversation has become very long. Press New chat.")
            history.append({"role": "user", "content": prompt})
            system, http = SYSTEM + store.settings()["houseStyle"], Http()
            turn, tools = (self._claude if c["kind"] == "anthropic" else self._openai), True
            for _ in range(ROUNDS):
                try:
                    more = turn(http, c, system, history, tools)
                except AiError as e:
                    if tools and e.status in (400, 404, 422) and "tool" in str(e).lower() and len(history) == before + 1:
                        tools = False  # a model without tools can still answer from what the question carries
                        continue
                    raise
                if self.stopped or not more:
                    break
            else:
                raise AiError("It kept looking things up without answering. Ask again, more specifically.")
            if not self.text and not self.stopped:
                raise AiError(f"{c['name']} sent an empty answer. Try again, or choose another model.")
        except AiError as e:
            self.error, self.login = self.error or str(e), e.login
        except Exception as e:
            self.error = self.error or f"The answer broke off ({type(e).__name__}). Try again."
        finally:
            if history is not None and (self.error or self.stopped):
                del history[before:]  # a broken turn would make every later request fail
            self.done = True

    def _say(self, t):
        if isinstance(t, list):  # some services send parts
            t = "".join(x.get("text", "") for x in t if isinstance(x, dict) and x.get("type") == "text")
        if t:
            if self.fresh and self.text:
                self.text += "\n\n"
            self.fresh = False
            self.text += t

    def _tool(self, name, raw):
        """Run one tool. Returns (result as text, whether it failed)."""
        name = str(name or "")
        try:
            args = json.loads(raw or "{}")
        except ValueError:
            return json.dumps({"INVALID_JSON": raw[:2000]}), True
        wrong = valid(name, args)
        if wrong:
            return json.dumps({"error": wrong}), True
        self.tools.append(name)
        try:
            out, bad = self.use_tool(name, args), False
        except Exception as e:
            out, bad = {"error": str(e)}, True
        t = json.dumps(out, ensure_ascii=False)
        return (t if len(t) <= MAX_RESULT else t[:MAX_RESULT] + "… (cut off; ask for less)"), bad

    # OpenAI's chat format
    def _openai(self, http, c, system, history, tools):
        body = {"model": c["model"], "messages": [{"role": "system", "content": system}] + history, "stream": True}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": p, "required": r}}} for n, d, p, r in TOOLS]
        self.fresh, text, calls, thought, why = True, len(self.text), [], "", None
        for ev in stream(http, c, "/chat/completions", body, self):
            if ev.get("error"):
                raise explain(c, ev["error"].get("code") if isinstance(ev["error"], dict) and isinstance(ev["error"].get("code"), int) else 500, json.dumps(ev))
            for ch in (ev.get("choices") or [])[:1]:
                d = ch.get("delta") or ch.get("message") or {}
                why = ch.get("finish_reason") or why
                self._say(d.get("content"))
                thought += d.get("reasoning_content") or ""
                for t in d.get("tool_calls") or []:
                    i, call = t.get("index"), None
                    if i is not None:
                        call = next((x for x in calls if x["i"] == i), None)
                    elif not t.get("id") and calls:
                        call = calls[-1]
                    if call is None:
                        call = {"i": i if i is not None else f"n{len(calls)}", "id": "", "name": "", "args": "", "extra": {}}
                        calls.append(call)
                    f = t.get("function") or {}
                    call["id"], call["name"] = call["id"] or t.get("id") or "", call["name"] or f.get("name") or ""
                    a = f.get("arguments")
                    call["args"] += a if isinstance(a, str) else json.dumps(a) if a else ""
                    call["extra"].update({k: v for k, v in t.items() if k not in ("index", "id", "type", "function")})  # e.g. Gemini's signature, wanted back unchanged
        if self.stopped:
            return False
        if why == "length":
            if calls:
                raise AiError("The answer was cut off at the model's length limit. Ask for something smaller.")
            self.text += "\n\n(Cut off at the model's length limit.)"
        if why == "content_filter" and len(self.text) == text:
            raise AiError(f"{c['name']} declined to answer this.")
        said = self.text[text:].strip()
        msg = {"role": "assistant", "content": said or (None if calls else "")}
        if calls:
            msg["tool_calls"] = [{**x["extra"], "id": x["id"] or f"call_{n}", "type": "function", "function": {"name": x["name"], "arguments": x["args"] or "{}"}} for n, x in enumerate(calls)]
            if thought:
                msg["reasoning_content"] = thought
        history.append(msg)
        for x in msg.get("tool_calls", []):
            if self.stopped:
                return False
            history.append({"role": "tool", "tool_call_id": x["id"], "content": self._tool(x["function"]["name"], x["function"]["arguments"])[0]})
        return bool(calls)

    # The Claude API
    def _claude(self, http, c, system, history, tools):
        body = {"model": c["model"], "max_tokens": 32000, "stream": True, "system": system, "messages": history, "cache_control": {"type": "ephemeral"}}
        if tools:
            body["tools"] = [{"name": n, "description": d, "input_schema": {"type": "object", "properties": p, "required": r}, "eager_input_streaming": True} for n, d, p, r in TOOLS]
        self.fresh, blocks, raw, why = True, {}, {}, None
        for ev in stream(http, c, "/messages", body, self):
            t = ev.get("type")
            if t == "error":
                raise explain(c, 529 if ev["error"].get("type") == "overloaded_error" else 500, json.dumps(ev))
            if t == "content_block_start":
                blocks[ev["index"]] = dict(ev["content_block"])
                raw[ev["index"]] = ""
                self.fresh = True
            elif t == "content_block_delta":
                b, d = blocks[ev["index"]], ev["delta"]
                if d["type"] == "text_delta":
                    b["text"] = b.get("text", "") + d["text"]
                    self._say(d["text"])
                elif d["type"] == "input_json_delta":
                    raw[ev["index"]] += d["partial_json"]
                elif d["type"] == "thinking_delta":
                    b["thinking"] = b.get("thinking", "") + d["thinking"]
                elif d["type"] == "signature_delta":
                    b["signature"] = b.get("signature", "") + d["signature"]
            elif t == "message_delta":
                why = ev["delta"].get("stop_reason") or why
        if self.stopped:
            return False
        if why == "refusal":
            raise AiError("Claude declined to answer this.")
        calls = [i for i, b in sorted(blocks.items()) if b["type"] == "tool_use"]
        if why == "max_tokens":
            if calls:
                raise AiError("The answer was cut off at the length limit. Ask for something smaller.")
            self.text += "\n\n(Cut off at the length limit.)"
        for i in calls:
            try:
                blocks[i]["input"] = json.loads(raw[i] or "{}")
            except ValueError:
                blocks[i]["input"] = {}
        # sent back exactly as it came, thinking included; an empty text block would be refused
        history.append({"role": "assistant", "content": [b for _, b in sorted(blocks.items()) if b["type"] != "text" or b.get("text")]})
        if why != "tool_use" or not calls:
            return False
        results = []
        for i in calls:
            if self.stopped:
                return False
            out, bad = self._tool(blocks[i]["name"], raw[i])
            results.append({"type": "tool_result", "tool_use_id": blocks[i]["id"], "content": out, **({"is_error": True} if bad else {})})
        history.append({"role": "user", "content": results})
        return True
