"""Mac: an icon in the menu bar that shows the app is running, with its address, network address and Quit.

Talks to Cocoa through ctypes, so nothing has to be installed. Everything here must run on the main thread: run()
takes it over and hands events to macOS, while the server works in another thread."""
import ctypes, subprocess
from ctypes import c_bool, c_char_p, c_double, c_long, c_ulong, c_void_p

from .brand import NAME, ROOT

objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
for f, res, args in (("objc_getClass", c_void_p, [c_char_p]), ("sel_registerName", c_void_p, [c_char_p]), ("objc_allocateClassPair", c_void_p, [c_void_p, c_char_p, c_ulong]),
                     ("objc_registerClassPair", None, [c_void_p]), ("class_addMethod", c_bool, [c_void_p, c_void_p, c_void_p, c_char_p]),
                     ("objc_autoreleasePoolPush", c_void_p, []), ("objc_autoreleasePoolPop", None, [c_void_p])):
    getattr(objc, f).restype, getattr(objc, f).argtypes = res, args
ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
_send = ctypes.cast(objc.objc_msgSend, c_void_p).value


class Size(ctypes.Structure):
    _fields_ = [("w", c_double), ("h", c_double)]


def msg(obj, sel, *args, res=c_void_p, types=()):
    """Call a method. Each call states its exact types, as Apple's own chips require."""
    return ctypes.CFUNCTYPE(res, c_void_p, c_void_p, *types)(_send)(obj, objc.sel_registerName(sel.encode()), *args)


cls = lambda name: objc.objc_getClass(name.encode())
text = lambda s: msg(cls("NSString"), "stringWithUTF8String:", s.encode(), types=[c_char_p])


def has_screen():
    """False when nobody is signed in at the screen, for example over SSH. Cocoa would then end the program."""
    g = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    g.CGSessionCopyCurrentDictionary.restype = c_void_p
    return bool(g.CGSessionCopyCurrentDictionary())


def copy(t):
    subprocess.run(["pbcopy"], input=t.encode(), check=False)


def confirm(question):
    a = msg(msg(cls("NSAlert"), "alloc"), "init")
    msg(a, "setMessageText:", text(question), types=[c_void_p])
    for b in ("Quit", "Cancel"):
        msg(a, "addButtonWithTitle:", text(b), types=[c_void_p])
    msg(msg(cls("NSApplication"), "sharedApplication"), "activateIgnoringOtherApps:", True, types=[c_bool])
    return msg(a, "runModal", res=c_long) == 1000


class Tray:
    """tip() gives the hover text, items() the menu: (label, action), action None for a grey line, or None for a separator."""

    def __init__(self, tip, items, reopen, before_exit):
        self.tip, self.items, self.reopen, self.before_exit = tip, items, reopen, before_exit
        self.shown, self.last, self.callbacks = [], None, []
        self.app = msg(cls("NSApplication"), "sharedApplication")
        msg(self.app, "setActivationPolicy:", 1, res=c_bool, types=[c_long])  # no Dock icon
        self.target = self._target()
        msg(self.app, "setDelegate:", self.target, types=[c_void_p])
        bar = msg(cls("NSStatusBar"), "systemStatusBar")
        self.item = msg(msg(bar, "statusItemWithLength:", -1.0, types=[c_double]), "retain")
        self.button = msg(self.item, "button")
        img = msg(msg(cls("NSImage"), "alloc"), "initWithContentsOfFile:", text(str(ROOT / "packaging/app.icns")), types=[c_void_p])
        if img:
            msg(img, "setSize:", Size(18, 18), res=None, types=[Size])
            msg(self.button, "setImage:", img, res=None, types=[c_void_p])
        else:
            msg(self.button, "setTitle:", text(NAME), res=None, types=[c_void_p])
        self.menu = msg(msg(cls("NSMenu"), "alloc"), "init")
        msg(self.menu, "setDelegate:", self.target, res=None, types=[c_void_p])
        msg(self.item, "setMenu:", self.menu, res=None, types=[c_void_p])
        self.fill()
        self.refresh()
        msg(self.app, "finishLaunching", res=None)

    def _target(self):
        """An object whose methods macOS calls: a menu choice, the menu opening, the app opened again, the Mac shutting down."""
        P = c_void_p
        c = objc.objc_allocateClassPair(cls("NSObject"), f"QHutchMenu{id(self)}".encode(), 0)

        def add(sel, f, res, *args, enc):
            def safe(_self, _cmd, *a):
                try:
                    return f(*a)
                except Exception:
                    import traceback
                    traceback.print_exc()
                    return 0 if res else None
            cb = ctypes.CFUNCTYPE(res, P, P, *args)(safe)
            self.callbacks.append(cb)  # kept, or macOS would call freed memory
            objc.class_addMethod(c, objc.sel_registerName(sel.encode()), ctypes.cast(cb, P), enc)

        add("choose:", lambda sender: self.act(msg(sender, "tag", res=c_long)), None, P, enc=b"v@:@")
        add("menuNeedsUpdate:", lambda menu: self.fill(), None, P, enc=b"v@:@")
        add("applicationShouldHandleReopen:hasVisibleWindows:", lambda app, seen: (self.reopen(), False)[1], c_bool, P, c_bool, enc=b"B@:@B")
        add("applicationShouldTerminate:", lambda app: (self.before_exit(), 1)[1], c_ulong, P, enc=b"Q@:@")
        objc.objc_registerClassPair(c)
        return msg(msg(c, "alloc"), "init")

    def fill(self):
        self.shown = self.items()
        msg(self.menu, "removeAllItems", res=None)
        for i, x in enumerate(self.shown):
            if x is None:
                msg(self.menu, "addItem:", msg(cls("NSMenuItem"), "separatorItem"), res=None, types=[c_void_p])
                continue
            it = msg(self.menu, "addItemWithTitle:action:keyEquivalent:", text(x[0]), objc.sel_registerName(b"choose:") if x[1] else None, text(""), types=[c_void_p] * 3)
            msg(it, "setTag:", i, res=None, types=[c_long])
            if x[1]:
                msg(it, "setTarget:", self.target, res=None, types=[c_void_p])

    def act(self, i):
        if 0 <= i < len(self.shown) and self.shown[i] and self.shown[i][1]:
            self.shown[i][1]()

    def refresh(self):
        t = self.tip()
        if t != self.last:
            msg(self.button, "setToolTip:", text(t), res=None, types=[c_void_p])
            self.last = t

    def say(self, title, line):
        """A Mac shows notifications only from signed apps, so nothing is shown; the menu closing is the answer."""

    def run(self, going):
        """Hand events to macOS while going() is true. Coming back to Python every second lets Ctrl+C and sign-out work."""
        mode = text("kCFRunLoopDefaultMode")
        msg(mode, "retain")
        while going():
            pool = objc.objc_autoreleasePoolPush()
            try:
                until = msg(cls("NSDate"), "dateWithTimeIntervalSinceNow:", 1.0, types=[c_double])
                e = msg(self.app, "nextEventMatchingMask:untilDate:inMode:dequeue:", c_ulong(-1).value, until, mode, True, types=[c_ulong, c_void_p, c_void_p, c_bool])
                if e:
                    msg(self.app, "sendEvent:", e, res=None, types=[c_void_p])
                self.refresh()
            finally:
                objc.objc_autoreleasePoolPop(pool)

    def close(self):
        msg(msg(cls("NSStatusBar"), "systemStatusBar"), "removeStatusItem:", self.item, res=None, types=[c_void_p])
