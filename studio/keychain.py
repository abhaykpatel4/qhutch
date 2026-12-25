"""Mac: saved passwords and keys are encrypted with a key kept in the login Keychain.

One random key per data folder lives in the Keychain, so macOS asks at most once, not for every password. The secrets
themselves stay in the app's database, encrypted with AES-256 and sealed with HMAC-SHA256. Only system libraries are used."""
import base64, ctypes, hashlib, hmac, os, threading
from ctypes import byref, c_int32, c_size_t, c_uint32, c_void_p

NOT_FOUND, DUPLICATE = -25300, -25299
_lock, _keys = threading.Lock(), {}


class KeychainError(OSError):
    pass


def _lib():
    s = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    P, U = c_void_p, c_uint32
    s.SecKeychainFindGenericPassword.argtypes = [P, U, ctypes.c_char_p, U, ctypes.c_char_p, ctypes.POINTER(U), ctypes.POINTER(P), ctypes.POINTER(P)]
    s.SecKeychainAddGenericPassword.argtypes = [P, U, ctypes.c_char_p, U, ctypes.c_char_p, U, ctypes.c_char_p, ctypes.POINTER(P)]
    s.SecKeychainItemFreeContent.argtypes, s.SecKeychainItemDelete.argtypes = [P, P], [P]
    for f in (s.SecKeychainFindGenericPassword, s.SecKeychainAddGenericPassword, s.SecKeychainItemFreeContent, s.SecKeychainItemDelete):
        f.restype = c_int32
    return s


def _find(s, service, account):
    n, data, item = c_uint32(), c_void_p(), c_void_p()
    r = s.SecKeychainFindGenericPassword(None, len(service), service, len(account), account, byref(n), byref(data), byref(item))
    if r:
        return r, None, None
    value = ctypes.string_at(data, n.value)
    s.SecKeychainItemFreeContent(None, data)
    return 0, value, item


def key(service, account, create):
    """The key for this data folder. A refusal or a locked Keychain raises; it never leads to a new key."""
    service, account = service.encode(), account.encode()
    with _lock:
        if (service, account) in _keys:
            return _keys[service, account]
        s = _lib()
        r, text, _ = _find(s, service, account)
        if r == NOT_FOUND and create:
            text = base64.b64encode(os.urandom(64))
            r = s.SecKeychainAddGenericPassword(None, len(service), service, len(account), account, len(text), text, None)
            if r == DUPLICATE:  # another copy of the app was quicker
                r, text, _ = _find(s, service, account)
        if r:
            raise KeychainError(f"The Keychain did not give the key ({r}).")
        _keys[service, account] = base64.b64decode(text)
        return _keys[service, account]


def forget(service, account):
    """Remove the key. For tests."""
    s = _lib()
    r, _, item = _find(s, service.encode(), account.encode())
    if not r:
        s.SecKeychainItemDelete(item)
    _keys.pop((service.encode(), account.encode()), None)


def _aes(k, iv, data, decrypt):
    c = ctypes.CDLL("/usr/lib/libSystem.B.dylib").CCCrypt
    c.restype = c_int32
    c.argtypes = [c_uint32, c_uint32, c_uint32, ctypes.c_char_p, c_size_t, ctypes.c_char_p, ctypes.c_char_p, c_size_t, c_void_p, c_size_t, ctypes.POINTER(c_size_t)]
    out, n = ctypes.create_string_buffer(len(data) + 16), c_size_t()
    r = c(1 if decrypt else 0, 0, 1, k, len(k), iv, data, len(data), out, len(out), byref(n))  # AES, PKCS7 padding, CBC
    if r:
        raise KeychainError(f"Encryption failed ({r}).")
    return out.raw[:n.value]


def seal(k, data):
    iv = os.urandom(16)
    body = iv + _aes(k[:32], iv, data, False)
    return body + hmac.new(k[32:], body, hashlib.sha256).digest()


def unseal(k, blob):
    body, tag = blob[:-32], blob[-32:]
    if len(blob) < 64 or not hmac.compare_digest(tag, hmac.new(k[32:], body, hashlib.sha256).digest()):
        raise KeychainError("This secret was changed or belongs to another key.")
    return _aes(k[:32], body[:16], body[16:], True)
