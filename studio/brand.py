"""Name and tagline, shared with the page. To rename the app, edit web/brand.json and web/icon.svg."""
import json, sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
_b = json.loads((ROOT / "web/brand.json").read_text("utf-8"))
NAME, SLUG, TAGLINE, REPO, EMAIL = _b["name"], _b["slug"], _b["tagline"], _b.get("repo", ""), _b.get("email", "")
VERSION = "0.3.0"
