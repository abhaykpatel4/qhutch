"""Fails if anything personal is about to be published. Run before every push: python tests/test_private.py"""
import json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {"vendor", "__pycache__", ".git", ".claude", "build", "dist"}
PUBLIC = r"(docs\.google\.com|accounts\.google\.com|oauth2\.googleapis\.com|sheets\.googleapis\.com|www\.googleapis\.com|claude\.ai|([\w-]+\.)?claude\.com|github\.com|trino\.io|python\.org|www\.python\.org|console\.cloud\.google\.com|openrouter\.ai|(api|platform)\.openai\.com|generativelanguage\.googleapis\.com|aistudio\.google\.com|(api|console)\.(groq\.com|mistral\.ai)|(api|platform)\.deepseek\.com|api\.anthropic\.com|schemas\.\w+\.org|schema\.org|www\.sitemaps\.org|abhaykpatel4\.github\.io|www\.w3\.org|([\w-]+\.)*example\.com|login\.invalid)"
RULES = {
    "a Google Sheet ID": r"spreadsheets/d/(?=[\w-]*\d)[\w-]{25,}|\b1[\w-]{43}\b",
    "a Google client ID": r"[\w-]+\.apps\.googleusercontent\.com",
    "a key or token": r"GOCSPX-|\bAIza[\w-]{30}|\bsk-[\w-]{20,}|\bgh[pousr]_\w{30,}|\bya29\.",
    "an email address": r"\b[\w.+-]+@(?!example\.com)[\w-]+\.(com|in|org|net|co|io)\b",
    "a link outside the allowed list": rf"https?://(?!{PUBLIC}(?:[/\"'`\s)<:?…]|$))[a-z0-9-]+(\.[a-z0-9-]+)+",
    "a Windows user folder": r"[A-Z]:[\\/]+Users[\\/]+\w",
}
ignored = lambda f: f.name in ("CLAUDE.local.md",) or "roadmap" in f.name or f.suffix in (".password", ".db", ".pyc") or f.name.startswith(".env")
if (ROOT / ".git").exists():  # then ask git what would really be published
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    files = [ROOT / n for n in names]
else:
    files = [f for f in ROOT.rglob("*") if f.is_file() and not ignored(f)]
CONTACT = json.loads((ROOT / "web/brand.json").read_text("utf-8")).get("email", "")  # the one address that is meant to be public
bad = []
for f in files:
    rel = f.relative_to(ROOT)
    if ignored(f): bad.append(f"{rel}: this file is private and must not be published"); continue
    if SKIP & set(rel.parts) or f == Path(__file__).resolve(): continue
    try: text = f.read_text("utf-8")
    except UnicodeDecodeError: continue
    for n, line in enumerate(text.splitlines(), 1):
        for what, rx in RULES.items():
            m = re.search(rx, line)
            if m and "127.0.0.1" not in m[0] and m[0] != CONTACT: bad.append(f"{rel}:{n}: {what}: {m[0][:60]}")
print("\n".join(bad) or f"Nothing personal found in {len(files)} files")
sys.exit(bool(bad))
