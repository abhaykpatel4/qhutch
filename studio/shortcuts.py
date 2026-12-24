"""Windows: icons for the app in the Start menu and on the desktop. Only made when switched on in Settings."""
import ctypes, os, subprocess, uuid
from pathlib import Path

from .brand import NAME, ROOT, TAGLINE
from .startup import KEY, command
from .system import FROZEN, OS

FOLDERS = {"startMenu": 0x02, "desktop": 0x10}


def path(kind):
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, FOLDERS[kind], None, 0, buf):
        raise OSError("Windows didn't give the folder.")
    return Path(buf.value) / f"{KEY}.lnk"


def status():
    return {k: path(k).exists() for k in FOLDERS} if OS == "windows" else None


def set_on(kind, on):
    f = path(kind)
    if on:
        exe, *args = command()[:-1]  # without --background: opening the icon opens the page
        save(f, exe, subprocess.list2cmdline(args), exe if FROZEN else str(ROOT / "packaging/app.ico"))
    else:
        f.unlink(missing_ok=True)
    return status()


def save(f, target, args, icon):
    """A .lnk file, through Windows' own IShellLink."""
    guid = lambda s: (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)
    ole = ctypes.OleDLL("ole32")
    ptr = ctypes.c_void_p

    def call(obj, n, *a):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        types = [ctypes.c_wchar_p if isinstance(x, str) else ctypes.c_int if isinstance(x, int) else ptr for x in a]
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, ptr, *types)(table[n])(obj, *a)

    started = ctypes.WinDLL("ole32").CoInitialize(None) >= 0
    link, file = ptr(), ptr()
    try:
        ole.CoCreateInstance(guid("00021401-0000-0000-C000-000000000046"), None, 1, guid("000214F9-0000-0000-C000-000000000046"), ctypes.byref(link))
        for n, v in ((20, target), (11, args), (9, os.path.dirname(target) if FROZEN else str(ROOT)), (7, TAGLINE)):
            call(link, n, v)
        call(link, 17, icon, 0)
        call(link, 0, ctypes.cast(guid("0000010b-0000-0000-C000-000000000046"), ptr), ctypes.cast(ctypes.byref(file), ptr))
        call(file, 6, str(f), 1)
    finally:
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ptr)
        for o in (file, link):
            if o:
                release(ctypes.cast(o, ctypes.POINTER(ctypes.POINTER(ptr))).contents[2])(o)
        if started:
            ctypes.WinDLL("ole32").CoUninitialize()
