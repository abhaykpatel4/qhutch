"""Windows: an icon by the clock that shows the app is running, with its address, network address and Quit.
Plain Windows calls through ctypes, so nothing has to be installed."""
import ctypes, os, threading
from ctypes import wintypes as w

from .brand import NAME, ROOT, SLUG

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
CLASS = SLUG + "-tray"
WM_CLOSE, WM_DESTROY, WM_TIMER, WM_COMMAND, WM_APP = 0x10, 0x02, 0x113, 0x111, 0x8001
LEFT_UP, RIGHT_UP = 0x202, 0x205
ADD, MODIFY, DELETE = 0, 1, 2


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("inst", w.HINSTANCE), ("icon", w.HANDLE),
                ("cursor", w.HANDLE), ("brush", w.HANDLE), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class ICONDATA(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT), ("msg", w.UINT), ("icon", w.HANDLE), ("tip", w.WCHAR * 128),
                ("state", w.DWORD), ("mask", w.DWORD), ("info", w.WCHAR * 256), ("version", w.UINT), ("title", w.WCHAR * 64), ("iflags", w.DWORD),
                ("guid", ctypes.c_byte * 16), ("balloon", w.HANDLE)]


def lib(name, **calls):
    d = ctypes.WinDLL(name, use_last_error=True)
    for f, (res, *args) in calls.items():
        getattr(d, f).restype, getattr(d, f).argtypes = res, args
    return d


H, U, P = w.HANDLE, w.UINT, ctypes.c_void_p
user = lib("user32", DefWindowProcW=(LRESULT, H, U, w.WPARAM, w.LPARAM), RegisterClassW=(w.ATOM, P), RegisterWindowMessageW=(U, w.LPCWSTR),
           CreateWindowExW=(H, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, H, H, H, P), LoadImageW=(H, H, w.LPCWSTR, U, ctypes.c_int, ctypes.c_int, U),
           GetMessageW=(ctypes.c_int, P, H, U, U), DispatchMessageW=(LRESULT, P), PostMessageW=(w.BOOL, H, U, w.WPARAM, w.LPARAM), SetTimer=(P, H, P, U, P),
           CreatePopupMenu=(H,), AppendMenuW=(w.BOOL, H, U, P, w.LPCWSTR), SetMenuDefaultItem=(w.BOOL, H, U, U), DestroyMenu=(w.BOOL, H),
           TrackPopupMenu=(ctypes.c_int, H, U, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, P), GetCursorPos=(w.BOOL, P), SetForegroundWindow=(w.BOOL, H),
           DestroyWindow=(w.BOOL, H), PostQuitMessage=(None, ctypes.c_int), GetSystemMetrics=(ctypes.c_int, ctypes.c_int),
           MessageBoxW=(ctypes.c_int, H, w.LPCWSTR, w.LPCWSTR, U), OpenClipboard=(w.BOOL, H), EmptyClipboard=(w.BOOL,), SetClipboardData=(H, U, H), CloseClipboard=(w.BOOL,))
shell = lib("shell32", Shell_NotifyIconW=(w.BOOL, w.DWORD, P))
kernel = lib("kernel32", GetModuleHandleW=(H, w.LPCWSTR), GlobalAlloc=(H, U, ctypes.c_size_t), GlobalLock=(P, H), GlobalUnlock=(w.BOOL, H))


def confirm(text):
    return user.MessageBoxW(None, text, NAME, 0x4 | 0x20 | 0x100 | 0x10000 | 0x40000) == 6  # yes/no, question, No first, in front


def copy(text):
    data = text.encode("utf-16-le") + b"\0\0"
    if user.OpenClipboard(None):
        user.EmptyClipboard()
        m = kernel.GlobalAlloc(2, len(data))
        ctypes.memmove(kernel.GlobalLock(m), data, len(data))
        kernel.GlobalUnlock(m)
        user.SetClipboardData(13, m)
        user.CloseClipboard()


class Tray:
    """tip() gives the hover text, items() the menu: (label, action), action None for a grey line, or None for a separator.
    The first item is what a click on the icon does."""

    def __init__(self, tip, items, hello=None):
        self.tip, self.items, self.hello = tip, items, hello
        self.hwnd, self.shown, self.last = None, False, None
        self.up = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def close(self):
        if self.up.wait(3) and self.hwnd:
            user.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            self.thread.join(3)

    def say(self, title, text):
        self.notify(MODIFY, 0x10, info=text[:255], title=title[:63], iflags=1)

    def notify(self, what, flags=0, **more):
        d = ICONDATA(size=ctypes.sizeof(ICONDATA), hwnd=self.hwnd, id=1, flags=flags, msg=WM_APP, icon=self.icon, **more)
        return bool(shell.Shell_NotifyIconW(what, ctypes.byref(d)))

    def refresh(self):
        """Also run by a timer: the taskbar may not be ready yet at sign-in, and the network address can change."""
        tip = self.tip()[:127]
        if not self.shown:
            self.shown = self.notify(ADD, 0x1 | 0x2 | 0x4, tip=tip)
            if self.shown and self.hello:
                self.say(*self.hello)
                self.hello = None
        elif tip != self.last:
            self.notify(MODIFY, 0x4, tip=tip)
        self.last = tip

    def loop(self):
        inst = kernel.GetModuleHandleW(None)
        self.proc = WNDPROC(self.message)  # kept, or Windows would call freed memory
        self.restarted = user.RegisterWindowMessageW("TaskbarCreated")
        user.RegisterClassW(ctypes.byref(WNDCLASS(proc=self.proc, inst=inst, name=CLASS)))
        size = user.GetSystemMetrics(49)
        self.icon = user.LoadImageW(None, str(ROOT / "packaging/app.ico"), 1, size, size, 0x10)
        self.hwnd = user.CreateWindowExW(0, CLASS, NAME, 0, 0, 0, 0, 0, None, None, inst, None)
        self.up.set()
        if not self.hwnd:
            return
        self.refresh()
        user.SetTimer(self.hwnd, 1, 4000, None)
        m = w.MSG()
        while user.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            user.DispatchMessageW(ctypes.byref(m))

    def act(self, n):
        items = self.items()
        if 0 <= n < len(items) and items[n] and items[n][1]:
            threading.Thread(target=items[n][1], daemon=True).start()  # a slow action must not freeze the icon

    def menu(self):
        m, at = user.CreatePopupMenu(), w.POINT()
        for i, x in enumerate(self.items()):
            user.AppendMenuW(m, 0x800 if x is None else 0 if x[1] else 0x3, i + 1, x and x[0].replace("&", "&&"))
        user.SetMenuDefaultItem(m, 1, 0)
        user.GetCursorPos(ctypes.byref(at))
        user.SetForegroundWindow(self.hwnd)  # or the menu would not close on a click elsewhere
        picked = user.TrackPopupMenu(m, 0x100 | 0x2 | 0x20, at.x, at.y, 0, self.hwnd, None)
        user.PostMessageW(self.hwnd, 0, 0, 0)
        user.DestroyMenu(m)
        return picked

    def message(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_APP and lp & 0xFFFF == LEFT_UP:
                self.act(0)
            elif msg == WM_APP and lp & 0xFFFF == RIGHT_UP:
                self.act(self.menu() - 1)
            elif msg == WM_COMMAND:
                self.act((wp & 0xFFFF) - 1)
            elif msg == WM_TIMER:
                self.refresh()
            elif msg == self.restarted:  # Explorer started again and forgot its icons
                self.shown = False
                self.refresh()
            elif msg == WM_CLOSE:
                self.notify(DELETE)
                user.DestroyWindow(hwnd)
            elif msg == WM_DESTROY:
                user.PostQuitMessage(0)
            else:
                return user.DefWindowProcW(hwnd, msg, wp, lp)
        except Exception:
            import traceback
            traceback.print_exc()
        return 0
