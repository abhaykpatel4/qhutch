"""A stand-in AI for tests, speaking both OpenAI's chat format (/v1) and the Claude API (/claude). Usage: python tests/fake_ai.py PORT
Words in the last question pick the behaviour."""
import json, socketserver, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN = []
SQL = "```sql\nSELECT 2\n```"


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def reply(self, code, d, ctype="application/json", **h):
        b = d if isinstance(d, bytes) else json.dumps(d).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        for k, v in h.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def events(self, evs, end=b"data: [DONE]\n\n", slow=0):
        self.send_response(200); self.send_header("Content-Type", "text/event-stream; charset=utf-8"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        for e in [b": hello\n\n"] + [b"data: " + json.dumps(e).encode() + b"\n\n" for e in evs] + [end]:
            for part in (e[:7], e[7:]):  # events arrive in pieces
                if part: self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part)); self.wfile.flush()
            time.sleep(slow)
        self.wfile.write(b"0\r\n\r\n")

    def do_GET(self):
        if self.path == "/seen": return self.reply(200, SEEN)
        self.reply(200, {"data": [{"id": "models/big"}, {"id": "small"}]})

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        claude = self.path.startswith("/claude")
        SEEN.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": b})
        key = self.headers.get("x-api-key") or (self.headers.get("Authorization") or "")[7:]
        if key != "good-key": return self.reply(401, {"error": {"message": f"Incorrect API key provided: {key}"}})
        last = next(m for m in reversed(b["messages"]) if m["role"] == "user" and isinstance(m["content"], str))["content"]
        used = b["messages"][-1]["role"] == "tool" or isinstance(b["messages"][-1]["content"], list)
        if "redirect" in last: return self.reply(307, {}, Location="http://127.0.0.1:9/steal")
        if "limit" in last: return self.reply(429, {"error": {"message": "Rate limit reached"}})
        if "notools" in last and b.get("tools"): return self.reply(400, {"error": {"message": "small does not support tools"}})
        if "slow" in last:
            try: return self.events([{"choices": [{"delta": {"content": f"{i} "}}]} for i in range(200)], slow=0.1)
            except OSError: return
        (self.claude if claude else self.openai)(last, used)

    def openai(self, last, used):
        say = lambda t, why=None: {"choices": [{"index": 0, "delta": {"content": t}, "finish_reason": why}]}
        if "whole" in last: return self.reply(200, {"choices": [{"message": {"role": "assistant", "content": "In one piece"}, "finish_reason": "stop"}]})
        if "tools please" in last and not used:
            c = lambda **t: {"choices": [{"index": 0, "delta": {"tool_calls": [t]}}]}
            return self.events([say("Looking. "), c(index=0, id="a", type="function", function={"name": "describe_table", "arguments": ""}, extra_content={"google": {"thought_signature": "sig"}}), c(index=0, function={"arguments": '{"table": '}),
                                c(index=0, function={"arguments": '"hive.sales.orders"}'}), c(index=1, id="b", type="function", function={"name": "propose_edit", "arguments": '{"note": "no sql"}'}), c(index=2, id="c", type="function", function={"name": "rm", "arguments": "{oops"}),
                                {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}, {"choices": [], "usage": {"total_tokens": 5}}])
        self.events([say("Here "), say("it is.\n" + SQL), say("", "stop")])

    def claude(self, last, used):
        d = lambda i, t, **k: {"type": "content_block_delta", "index": i, "delta": {"type": t, **k}}
        s = lambda i, **k: {"type": "content_block_start", "index": i, "content_block": k}
        end = lambda why: [{"type": "message_delta", "delta": {"stop_reason": why}}, {"type": "message_stop"}]
        if "refuse" in last: return self.events(end("refusal"), b"")
        if "tools please" in last and not used:
            return self.events([{"type": "message_start", "message": {}}, s(0, type="thinking", thinking="", signature=""), d(0, "thinking_delta", thinking="hm"), d(0, "signature_delta", signature="SIG"), {"type": "content_block_stop", "index": 0},
                                s(1, type="text", text=""), d(1, "text_delta", text="Looking."), s(2, type="tool_use", id="t1", name="describe_table", input={}), d(2, "input_json_delta", partial_json='{"table":'), d(2, "input_json_delta", partial_json=' "hive.sales.orders"}'),
                                s(3, type="tool_use", id="t2", name="run_query", input={}), d(3, "input_json_delta", partial_json='{"sql": "SEL')] + end("tool_use"), b"")
        self.events([s(0, type="text", text=""), d(0, "text_delta", text="Here it is.\n" + SQL)] + end("end_turn"), b"")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, *a): pass  # a stopped answer closes the connection
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    Server(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
