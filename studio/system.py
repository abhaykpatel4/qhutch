"""What differs between Windows, Mac and Linux when the app starts."""
import os, ssl, subprocess, sys

OS = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
FROZEN = bool(getattr(sys, "frozen", False))
CERTS = ["/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
         "/etc/ssl/ca-bundle.pem", "/etc/ca-certificates/extracted/tls-ca-bundle.pem"]


def prepare():
    if OS == "windows":
        return
    if FROZEN:  # the packaged app's own libraries must not leak into the browser, terminal or Claude it opens
        for k in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            was = os.environ.pop(k + "_ORIG", None)
            if was:
                os.environ[k] = was
            else:
                os.environ.pop(k, None)
    # Python looks for certificates where it was built, which may not exist on this computer
    d = ssl.get_default_verify_paths()
    if not os.environ.get("SSL_CERT_FILE") and not d.cafile and not (d.capath and os.listdir(d.capath)):
        hit = next((c for c in CERTS if os.path.exists(c)), None)
        if hit:
            os.environ["SSL_CERT_FILE"] = hit


def detach(argv):
    """Mac app only: carry on in a separate process and let the one macOS started end. Otherwise macOS sees
    the app as already running and does nothing when its icon is opened again."""
    if OS != "mac" or not FROZEN or {"--background", "--no-browser", "--child"} & set(argv):
        return False
    subprocess.Popen([sys.executable, *argv, "--child"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    return True
