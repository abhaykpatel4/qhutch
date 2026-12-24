"""Suggestions mined from your own SQL: history, saved queries, Google Sheets and files.

Learns which tables you use, the columns you use with them, how you join and filter them,
and what you usually type next. Nothing leaves this computer.
"""
import re, threading
from collections import Counter, defaultdict

TOKEN = re.compile(r"""(?P<ws>\s+)|(?P<com>--[^\n]*|/\*.*?(?:\*/|\Z))|(?P<str>'(?:[^']|'')*(?:'|\Z))
 |(?P<qid>"(?:[^"]|"")*(?:"|\Z))|(?P<num>\d+(?:\.\d+)?)|(?P<id>[A-Za-z_@$][\w@$]*)|(?P<op><>|!=|>=|<=|\|\||->|=>|.)""", re.S | re.X)
DATE = re.compile(r"^'\d{4}-\d\d-\d\d")
STOP = {"where", "join", "left", "right", "inner", "full", "cross", "group", "order", "having", "limit", "union",
        "on", "window", "except", "intersect", "natural", "using", "select", "from", "as", "tablesample", "offset", "fetch", "with", "unnest", "lateral", "values", "set", "and", "or", "when", "then", "else", "end"}
SQL_START = re.compile(r"^\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*\(?\s*(with|select|insert|create|update|delete|merge|show|describe|explain)\b", re.I | re.S)


def looks_like_sql(s):
    return isinstance(s, str) and len(s) > 20 and bool(SQL_START.match(s))


def tokens(sql):
    """[(kind, text, start, end)] without whitespace and comments."""
    return [(m.lastgroup, m.group(), m.start(), m.end()) for m in TOKEN.finditer(sql) if m.lastgroup not in ("ws", "com")]


def norm(kind, text):
    if kind == "str":
        return "'date'" if DATE.match(text) else text.lower()
    if kind == "num":
        return "#"
    return text.lower().strip('"') if kind in ("id", "qid") else text


def read_name(tk, i):
    """Read a dotted name starting at token i. Returns (name, next index)."""
    parts = []
    while i < len(tk) and tk[i][0] in ("id", "qid"):
        parts.append(tk[i][1].strip('"'))
        i += 1
        if i < len(tk) and tk[i][1] == ".":
            i += 1
        else:
            break
    return ".".join(parts), i


def table_refs(tk):
    """Tables after FROM / JOIN with their aliases: [(name, alias, index after)]"""
    ctes = {tk[i][1].lower() for i in range(len(tk) - 2) if tk[i][0] == "id" and tk[i + 1][1].lower() == "as" and tk[i + 2][1] == "("}
    out, i = [], 0
    while i < len(tk):
        if tk[i][0] == "id" and tk[i][1].lower() in ("from", "join", "into", "update"):
            i += 1
            while i < len(tk) and tk[i][0] in ("id", "qid") and tk[i][1].lower() not in STOP:
                name, i = read_name(tk, i)
                alias = None
                if i < len(tk) and tk[i][1].lower() == "as":
                    i += 1
                if i < len(tk) and tk[i][0] in ("id", "qid") and tk[i][1].lower() not in STOP:
                    alias = tk[i][1].strip('"')
                    i += 1
                if name.lower() not in ctes and (i >= len(tk) or tk[i][1] != "("):
                    out.append((name, alias, i))
                if i < len(tk) and tk[i][1] == ",":
                    i += 1
                else:
                    break
        else:
            i += 1
    return out


def key_of(name):
    """schema.table, so 'hive.sales.x' and 'sales.x' are the same table."""
    return ".".join(name.lower().split(".")[-2:])


def spans(tk, start, stops):
    """Index of the token that ends a clause at the same bracket depth."""
    d, i = 0, start
    while i < len(tk):
        t = tk[i][1].lower()
        if t == "(":
            d += 1
        elif t == ")":
            d -= 1
            if d < 0:
                return i
        elif t == ";" or (d == 0 and t in stops):
            return i
        i += 1
    return i


CLAUSE = {"where", "join", "left", "right", "inner", "full", "cross", "group", "order", "having", "limit", "union", "window", "select", "from"}


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.docs = []
        self.reset()

    def reset(self):
        self.tables, self.spelling = Counter(), {}
        self.cols, self.joins, self.filters = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
        self.aliases = defaultdict(Counter)
        self.grams = defaultdict(list)
        self.streams = []

    def build(self, docs):
        """docs: [{title, sql, source}], oldest first."""
        fresh, seen, out = Engine.__new__(Engine), set(), []
        fresh.reset()
        for d in reversed(docs):
            k = re.sub(r"\s+", " ", d["sql"]).strip().lower()
            if k in seen or len(d["sql"]) > 60000:
                continue
            seen.add(k)
            out.append(d)
            if len(out) >= 4000:
                break
        out.reverse()
        for n, d in enumerate(out):
            try:
                fresh.learn(n, d["sql"])
            except Exception:
                fresh.streams = fresh.streams[:n] + [([], [], "")]
        with self.lock:
            for a in ("tables", "spelling", "cols", "joins", "filters", "aliases", "grams", "streams"):
                setattr(self, a, getattr(fresh, a))
            self.docs = out

    def learn(self, n, sql):
        tk = tokens(sql)
        ns = [norm(t[0], t[1]) for t in tk]
        self.streams.append((tk, ns, sql))
        for i in range(1, len(ns)):
            g = self.grams[(ns[i - 1], ns[i])]
            g.append((n, i + 1))
            if len(g) > 80:
                del g[0]
        refs = table_refs(tk)
        by_alias = {}
        for name, alias, _ in refs:
            if "." not in name:
                continue
            k = key_of(name)
            self.tables[k] += 1
            self.spelling.setdefault(k, Counter())[name] += 1
            by_alias[(alias or name.split(".")[-1]).lower()] = k
            if alias:
                self.aliases[k][alias] += 1
        only = next(iter(set(by_alias.values()))) if len(set(by_alias.values())) == 1 else None
        for i in range(len(tk) - 2):
            if tk[i][0] == "id" and tk[i + 1][1] == "." and tk[i + 2][0] == "id" and (i == 0 or tk[i - 1][1] != "."):
                k = by_alias.get(tk[i][1].lower())
                if k:
                    self.cols[k][tk[i + 2][1].lower()] += 1
        for i, t in enumerate(tk):
            w = t[1].lower()
            if w == "on" and t[0] == "id":
                end = spans(tk, i + 1, CLAUSE)
                self._clause(tk[i + 1:end], sql, by_alias, None, self.joins, True)
            elif w == "where" and t[0] == "id":
                end = spans(tk, i + 1, CLAUSE)
                self._clause(tk[i + 1:end], sql, by_alias, only, self.filters, False)

    def _clause(self, tk, sql, by_alias, only, sink, whole):
        """Store conditions as templates with {n} in place of aliases."""
        parts, cur, d, between = [], [], 0, False
        for t in tk:
            w = t[1].lower()
            d += (w == "(") - (w == ")")
            if w == "between":
                between = True
            if w == "and" and d == 0 and not whole:
                if between:
                    between = False
                else:
                    parts.append(cur); cur = []
                    continue
            cur.append(t)
        parts.append(cur)
        for p in parts:
            if not p or len(p) > 60 or any(t[1].lower() == "select" for t in p):
                continue
            used, s, pos = [], "", p[0][2]
            for j, t in enumerate(p):
                nxt = p[j + 1][1] if j + 1 < len(p) else ""
                k = by_alias.get(t[1].lower()) if t[0] == "id" and nxt == "." else None
                if k:
                    if k not in used:
                        used.append(k)
                    s += sql[pos:t[2]].replace("{", "{{").replace("}", "}}") + "{%d}" % used.index(k)
                    pos = t[3]
            s = re.sub(r"\s+", " ", s + sql[pos:p[-1][3]].replace("{", "{{").replace("}", "}}")).strip()
            if whole and len(used) == 2:
                sink[tuple(sorted(used))][(s, tuple(used))] += 1
            elif not whole and len(used) == 1:
                sink[used[0]][s] += 1
            elif not whole and only and not used and p[0][0] == "id":
                sink[only][s] += 1

    # --- lookups used by the editor
    def known_tables(self):
        with self.lock:
            return [{"name": self.spelling[k].most_common(1)[0][0], "uses": c,
                     "alias": (self.aliases[k].most_common(1) or [("", 0)])[0][0]} for k, c in self.tables.most_common(3000)]

    def context(self, tables):
        """tables: [{name, alias}] in the statement being edited."""
        with self.lock:
            res = {"columns": {}, "filters": [], "joins": []}
            named = [(key_of(t["name"]), t.get("alias") or t["name"].split(".")[-1], bool(t.get("alias"))) for t in tables]
            for (k, a, has), t in zip(named, tables):
                res["columns"][t["name"]] = dict(self.cols[k].most_common(200)) if k in self.cols else {}
                for tpl, c in (self.filters[k].most_common(12) if k in self.filters else []):
                    text = tpl.format(a) if "{0}" in tpl else tpl.replace("{{", "{").replace("}}", "}")
                    if not has and len(tables) == 1:
                        text = re.sub(rf"\b{re.escape(a)}\.", "", text)
                    res["filters"].append({"text": text, "uses": c, "table": t["name"]})
            for i in range(len(named)):
                for j in range(i):
                    pair = tuple(sorted((named[i][0], named[j][0])))
                    for (tpl, order), c in (self.joins[pair].most_common(6) if pair in self.joins else []):
                        al = {named[i][0]: named[i][1], named[j][0]: named[j][1]}
                        res["joins"].append({"text": tpl.format(*[al[o] for o in order]), "uses": c,
                                             "right": named[i][1], "left": named[j][1]})
            res["filters"].sort(key=lambda f: -f["uses"])
            return res

    def partners(self, tables):
        """Tables you usually join to the ones already in the statement."""
        ks, out = {key_of(t) for t in tables}, Counter()
        with self.lock:
            for pair, conds in self.joins.items():
                for a, b in (pair, pair[::-1]):
                    if a in ks and b not in ks:
                        out[b] += sum(conds.values())
            return {self.spelling[k].most_common(1)[0][0]: c for k, c in out.items() if k in self.spelling}

    def inline(self, before):
        """Ghost text: what followed the same words in your earlier queries."""
        tail = before[-1500:]
        tk = tokens(tail)
        if len(tk) < 2 or re.search(r"--[^\n]*$", tail) or tail.count("'") % 2:
            return None
        partial = ""
        if tk[-1][0] == "id" and tk[-1][3] == len(tail):
            partial, tk = tk[-1][1].lower(), tk[:-1]
        ns = [norm(t[0], t[1]) for t in tk]
        if len(ns) < 2:
            return None
        best, votes = 0, defaultdict(float)
        with self.lock:
            for n, i in self.grams.get((ns[-2], ns[-1]), ()):
                stk, sns, sql = self.streams[n]
                if i >= len(stk) or (partial and not sns[i].startswith(partial)):
                    continue
                m = 2
                while m < 24 and m < len(ns) and i - m - 1 >= 0 and sns[i - m - 1] == ns[-m - 1]:
                    m += 1
                if m < best:
                    continue
                if m > best:
                    best = m
                    votes.clear()
                start = stk[i][2] + len(partial)
                nl = sql.find("\n", start)
                line = sql[start:nl if nl >= 0 else len(sql)]
                if not line.strip():
                    continue
                gap = "" if partial else sql[stk[i - 1][3]:stk[i][2]]
                votes[(line.split("--")[0].rstrip()[:300], gap)] += 1 + n / (len(self.streams) + 1)
        # Two matching words alone are too weak a hint unless a word is part-typed or the pattern repeats.
        if not votes:
            return None
        (text, gap), score = max(votes.items(), key=lambda kv: kv[1])
        if not text or (best < 3 and not (len(partial) >= 2 and score >= 2)):
            return None
        if partial:
            return text
        if tail[-1:].isspace():
            return text
        return (gap if "\n" in gap else (" " if gap else "")) + text

    def search(self, q, limit=60):
        words = q.lower().split()
        out = []
        with self.lock:
            for n in range(len(self.docs) - 1, -1, -1):
                d = self.docs[n]
                hay = (d["title"] + " " + d["sql"]).lower()
                if all(w in hay for w in words):
                    score = sum(3 for w in words if w in d["title"].lower())
                    out.append((-score, -n, {**d, "sql": d["sql"]}))
        return [d for *_, d in sorted(out, key=lambda x: x[:2])[:limit]]
