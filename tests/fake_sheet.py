"""A Google Sheet in memory that applies batchUpdate requests, for tests."""
import re
from urllib.parse import unquote


class FakeGoogle:
    def __init__(self, tabs, rows=60, cols=8):
        self.reads = []
        self.t = {n: {"id": i + 1, "cells": [r + [""] * (cols - len(r)) for r in g] + [[""] * cols for _ in range(rows - len(g))]} for i, (n, g) in enumerate(tabs.items())}

    made = None  # the last sheet created: its title, cells and requests
    def signed_in(self): return True
    def can_write(self): return True

    def grid(self, name):
        g = [list(r) for r in self.t[name]["cells"]]
        while g and not any(g[-1]): g.pop()
        return [r[:max([i + 1 for i, c in enumerate(r) if c != ""] or [0])] for r in g]

    def call(self, method, path, data=None):
        if method == "GET" and "/values/" in path:
            name, rng = re.fullmatch(r"'(.*)'!(.*)", unquote(path.split("/values/")[1])).groups()
            g = self.grid(name.replace("''", "'"))
            if rng == "1:1": return {"values": g[:1]}
            c1, r1, c2 = re.fullmatch(r"([A-Z])(\d+):([A-Z])", rng).groups()
            self.reads.append(rng)
            return {"values": [r[ord(c1) - 65:ord(c2) - 64] for r in g[int(r1) - 1:]]}
        if method == "GET":
            return {"properties": {"title": "Fake"}, "sheets": [{"properties": {"sheetId": t["id"], "title": n, "gridProperties": {"rowCount": len(t["cells"]), "columnCount": len(t["cells"][0])}}} for n, t in self.t.items()]}
        if path == "":
            p = data["sheets"][0]
            head = [c["userEnteredValue"]["stringValue"] for c in p["data"][0]["rowData"][0]["values"]]
            size = p["properties"]["gridProperties"]
            self.made = {"title": data["properties"]["title"], "size": (size["rowCount"], size["columnCount"]), "cells": {1: head}, "dates": [], "parts": 0}
            return {"spreadsheetId": "new" + "n" * 30}
        if path.endswith("/values:batchUpdate"):
            assert path.startswith("new") and data["valueInputOption"] == "RAW", "only the new sheet, and never as formulas"
            at = int(data["data"][0]["range"].split("!A")[1])
            self.made["parts"] += 1
            for i, row in enumerate(data["data"][0]["values"]):
                assert at + i <= self.made["size"][0] and len(row) == self.made["size"][1]
                self.made["cells"][at + i] = row
            return {}
        if path.startswith("new"):
            self.made["dates"] += [r["repeatCell"]["range"]["startColumnIndex"] for r in data["requests"]]
            return {}
        for r in data["requests"]:
            (kind, a), = r.items()
            sid = a.get("sheetId") or (a.get("range") or a.get("start"))["sheetId"]
            g = next(t["cells"] for t in self.t.values() if t["id"] == sid)
            if kind == "insertDimension":
                s, e = a["range"]["startIndex"], a["range"]["endIndex"]
                assert 0 < s < len(g), "Google refuses an insert outside the grid"
                g[s:s] = [[""] * len(g[0]) for _ in range(e - s)]
            elif kind == "appendDimension":
                if a["dimension"] == "ROWS": g += [[""] * len(g[0]) for _ in range(a["length"])]
                else: [row.extend([""] * a["length"]) for row in g]
            elif kind == "updateCells":
                for c, v in enumerate(a["rows"][0]["values"]):
                    x = v.get("userEnteredValue", {})
                    assert g[a["start"]["rowIndex"]][a["start"]["columnIndex"] + c] == "", "would overwrite a cell"
                    g[a["start"]["rowIndex"]][a["start"]["columnIndex"] + c] = x.get("stringValue", x.get("numberValue", ""))
            else:
                raise AssertionError(kind)
        return {}


SECTIONS = [["", "Ownership", "Head", "Notes", "Query", "ER"], ["Payments"], ["", "", "Daily users", "", "select 1"], ["", "", "Spill", "", "select 2", "select 2b"], [],
            ["Cards"], ["Core", "Me", "Quick code", "", "select 3"]]
LOG = [["Date", "Mail sub /Head", "Request by", "What Why", "Notes(if any)", "Query", "", "easy report"],
       [45370, "Tracker", "Sam", "", "Basic", "select 1"], [45371, "Old", "Ana", "", "", "select 0", "select 0b"]]
