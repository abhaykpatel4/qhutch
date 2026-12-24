"""SQL layout in the house style. Only whitespace and keyword case change: if anything else would, the
original text is returned untouched."""
import re

from .suggest import TOKEN

UP = set("select from where join left right inner full outer cross on and or group order by having limit union all "
         "distinct with as insert into create table view values case when then between like is not null exists "
         "partition intersect except offset set drop if delete update".split())
LOW = set("sum count min max avg approx_distinct count_if arbitrary max_by min_by array_agg row_number rank dense_rank "
          "lag lead first_value last_value else end over in".split())
FUNC_LIKE = {"in", "over", "from", "as", "on", "and", "or", "not", "exists", "when", "then", "else", "select", "where", "by", "join", "all", "union"}
JOINERS = {"left", "right", "inner", "full", "cross", "join", "natural"}


def lex(sql):
    return [(m.lastgroup, m.group()) for m in TOKEN.finditer(sql) if m.lastgroup != "ws"]


def fingerprint(sql):
    return [(k, t.lower() if k == "id" else t.rstrip()) for k, t in lex(sql)]


def trailing_comments(sql):
    """Positions of comments that share a line with the code before them."""
    out, n, line = set(), 0, False
    for m in TOKEN.finditer(sql):
        if m.lastgroup == "ws":
            line = line and "\n" not in m.group()
            continue
        if m.lastgroup == "com" and line:
            out.add(n)
        n, line = n + 1, True
    return out


def format_sql(sql):
    try:
        out = Fmt(lex(sql), trailing_comments(sql)).run()
    except Exception:
        return sql, False
    return (out, True) if fingerprint(out) == fingerprint(sql) else (sql, False)


class Fmt:
    def __init__(self, tk, trailing=()):
        self.trailing = trailing
        self.tk, self.out, self.col = tk, [], 0

    def put(self, s):
        self.out.append(s)
        nl = s.rfind("\n")
        self.col = len(s) - nl - 1 if nl >= 0 else self.col + len(s)

    def nl(self, indent):
        while self.out and self.out[-1].strip() == "" and self.out[-1]:
            self.out.pop()
        if self.out:
            self.out.append("\n" + " " * indent)
        self.col = indent

    def run(self):
        base, frames, cases = 0, [], []  # frames: (base, clause, kind, cases, between)
        clause, between, prev, prevk = "", False, "", ""
        fresh = True
        for i, (k, t) in enumerate(self.tk):
            w = t.lower() if k == "id" else t
            nxt = self.tk[i + 1][1].lower() if i + 1 < len(self.tk) else ""
            word = (t.upper() if w in UP else w if w in LOW else t) if k == "id" else t
            if prev == ".":
                word = t
            broke = fresh
            if k == "com":
                if fresh and i in self.trailing and self.out and self.out[-1].startswith("\n"):
                    self.out.pop()
                    fresh = False
                if t.startswith("--"):
                    if self.out and not fresh:
                        self.put("  ")
                    self.put(t.rstrip())
                    self.nl({"select": base + 7, "where": base + 8}.get(clause, base + 2))
                    fresh = True
                    prev = "\n"
                else:
                    self.put(("" if fresh else " ") + t)
                    fresh = False
                    prev = t
                continue
            inline = bool(frames) and frames[-1][2] == "inline" and self.depth_inline
            isw = k == "id" and prev != "."
            if isw and not inline:
                if w == "select":
                    if prev not in ("(", "") and not fresh:
                        self.nl(base); broke = True
                    clause = "select"
                elif w == "with" and prev in ("", ";", "\n"):
                    clause = "with"
                elif w == "from" and clause == "select" and not cases and not between:
                    self.nl(base + 2); broke = True; clause = "from"
                elif w in JOINERS and clause in ("from", "on") and prev not in JOINERS | {"outer"} and nxt != "(":
                    self.nl(base + 2); broke = True; clause = "from"
                elif w == "on" and clause == "from":
                    clause = "on"
                elif w == "where":
                    self.nl(base + 2); broke = True; clause = "where"
                elif (w in ("group", "order") and nxt == "by") or w in ("having", "limit", "offset"):
                    self.nl(base + 8); broke = True; clause = "tail"
                elif w in ("union", "intersect", "except"):
                    self.nl(base); broke = True; clause = "set"
                elif w in ("and", "or") and clause == "where" and not cases:
                    if w == "and" and between:
                        between = False
                    elif w == "and":
                        self.nl(base + 8); broke = True
                elif w == "and" and between:
                    between = False
            if isw:
                if w == "between":
                    between = True
                elif w == "case":
                    cases.append(None)
                elif w in ("when", "else") and cases and not inline:
                    if w == "when" and cases[-1] is None:
                        cases[-1] = self.col + (0 if broke or prev == "(" else 1)
                    elif cases[-1] is not None:
                        self.nl(cases[-1]); broke = True
                elif w == "end" and cases:
                    c = cases.pop()
                    if c is not None and not inline:
                        self.nl(max(c - 4, 0)); broke = True
            if t == ")":
                if frames:
                    base, clause, kind, cases, between = frames.pop()
                    self.depth_inline = any(f[2] == "inline" for f in frames)
                    if kind == "cte":
                        self.nl(base); broke = True
                self.put(t)
                fresh = False
                prev, prevk = t, "op"
                continue
            space = not broke and prev not in ("", "(", ".", "[", "{", "\n") and t not in (",", ")", ".", ";", "]", "[", "(")
            if t == "(" and prevk == "op" and prev not in ("(", ".", ")", "[") and not broke:
                space = True
            if t == "(" and prev in ("and", "or", "then", "else", "when", "select", "where", "distinct", "by", "="):
                space = True
            if k == "str" and prev in ("date", "timestamp", "interval") and prev != "interval":
                space = False
            if t in ("[",) or (prevk == "op" and prev == "[" ):
                space = False
            self.put((" " if space else "") + word)
            fresh = False
            if t == "(":
                j = i + 1
                while j < len(self.tk) and self.tk[j][0] == "com":
                    j += 1
                sub = j < len(self.tk) and self.tk[j][1].lower() in ("select", "with")
                kind = "cte" if sub and clause == "with" else "sub" if sub else "inline"
                frames.append((base, clause, kind, cases, between))
                cases, between = [], False
                if kind == "cte":
                    self.nl(base); fresh = True; clause = ""
                elif kind == "sub":
                    base = self.col; clause = ""; fresh = True
                else:
                    self.depth_inline = True
                if sub:
                    self.depth_inline = False
            elif t == "," and not frames_inline(frames, self):
                if clause == "select" and not cases:
                    self.nl(base + 7); fresh = True
                elif clause == "with":
                    self.nl(base); fresh = True
            elif t == ";":
                self.put("\n"); self.nl(0)
                base, frames, cases, clause, between, fresh = 0, [], [], "", False, True
                self.depth_inline = False
                prev, prevk = "", ""
                continue
            prev, prevk = (w if k == "id" else t), k
        return "".join(self.out).rstrip() + "\n"

    depth_inline = False


def frames_inline(frames, f):
    return bool(frames) and frames[-1][2] == "inline" and f.depth_inline
