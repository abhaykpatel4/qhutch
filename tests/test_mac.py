"""Mac only: passwords encrypted with the Keychain, and the menu bar icon. Run: python tests/test_mac.py"""
import base64, os, sys, tempfile, threading, time
from pathlib import Path

if sys.platform != "darwin":
    sys.exit("Mac only.")
home = os.environ["QHUTCH_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import keychain, store
from studio.brand import NAME

try:
    s = store.Store()
    assert store.protection() == "keychain"
    s.secret_set("pw:1", "pässword ✓")
    raw = s.get("secrets")["pw:1"]
    assert raw.startswith("mac:") and s.secret_get("pw:1") == "pässword ✓" and store.protect("a") != store.protect("a")
    for n in (0, 1, 15, 16, 17, 5000):  # every padding case
        k = keychain.key(NAME, home, False)
        assert keychain.unseal(k, keychain.seal(k, b"x" * n)) == b"x" * n, n
    b = bytearray(base64.b64decode(raw[4:])); b[20] ^= 1  # a changed secret is refused, not misread
    s.put("secrets", {"pw:1": "mac:" + base64.b64encode(bytes(b)).decode(), "old": "plain:" + base64.b64encode(b"before").decode()})
    assert s.secret_get("pw:1") is None
    s.upgrade_secrets()  # from versions that did not encrypt
    assert s.get("secrets")["old"].startswith("mac:") and s.secret_get("old") == "before"
    keychain._keys.clear()  # as after a restart
    assert s.secret_get("old") == "before"
    keychain.forget(NAME, home)
    try: keychain.key(NAME, home, False); raise SystemExit("made a new key where one was missing")
    except keychain.KeychainError: assert s.secret_get("old") is None
finally:
    keychain.forget(NAME, home)
print("Keychain checks passed")

from studio import tray_mac as t
if not t.has_screen():
    sys.exit("No screen session, so the menu bar was not tested")
did = []
x = t.Tray(lambda: "tip", lambda: [("Open", lambda: did.append("open")), None, ("Grey & plain", None), ("Quit ✓", lambda: did.append("quit"))], lambda: did.append("again"), lambda: did.append("bye"))
item = lambda i: t.msg(x.menu, "itemAtIndex:", i, types=[t.c_long])
words = lambda o: t.msg(t.msg(o, "title"), "UTF8String", res=t.c_char_p).decode()
assert t.msg(x.menu, "numberOfItems", res=t.c_long) == 4 and [words(item(i)) for i in (0, 2, 3)] == ["Open", "Grey & plain", "Quit ✓"]
assert t.msg(x.button, "image") and not t.msg(item(2), "action")
for i in (0, 2, 3):
    t.msg(x.target, "choose:", item(i), res=None, types=[t.c_void_p])
assert did == ["open", "quit"], did
assert not t.msg(x.target, "applicationShouldHandleReopen:hasVisibleWindows:", x.app, False, res=t.c_bool, types=[t.c_void_p, t.c_bool])
assert t.msg(x.target, "applicationShouldTerminate:", x.app, res=t.c_ulong, types=[t.c_void_p]) == 1 and did[2:] == ["again", "bye"], did
end = time.time() + 2.5
x.run(lambda: time.time() < end)  # hands events over and comes back
x.close()
print("Menu bar checks passed")
