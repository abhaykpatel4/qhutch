"""QHutch. Run: python app.py [--port 8765] [--background]

--background  start without opening the browser (used when starting at sign-in)
"""
import sys

if sys.version_info < (3, 9):
    sys.exit("This app needs Python 3.9 or newer.")


def main(argv):
    from studio import system
    system.prepare()
    if "--mcp" in argv:
        from studio.bridge import main as bridge
        return bridge()
    if system.detach(argv):
        return
    from studio.store import HOME
    if sys.stdout is None or sys.stderr is None or "--child" in argv:  # no console: the .exe, the Mac app, or pythonw
        log = HOME / "app.log"
        big = log.exists() and log.stat().st_size > 1_000_000
        sys.stdout = sys.stderr = open(log, "w" if big else "a", encoding="utf-8", buffering=1)
    from studio.server import serve
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else 8765
    serve(port, not {"--background", "--no-browser"} & set(argv))


if __name__ == "__main__":
    main(sys.argv[1:])
