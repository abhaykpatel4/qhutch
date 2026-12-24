"""QHutch. Run: python app.py [--port 8765] [--background]

--background  start without opening the browser (used when starting with Windows)
"""
import sys

if sys.version_info < (3, 9):
    sys.exit("This app needs Python 3.9 or newer.")

if __name__ == "__main__":
    if "--mcp" in sys.argv:
        from studio.bridge import main
        main()
    else:
        from studio.store import HOME
        if sys.stdout is None or sys.stderr is None:  # no console: the .exe, or pythonw
            sys.stdout = sys.stderr = open(HOME / "app.log", "w", encoding="utf-8", buffering=1)
        from studio.server import serve
        port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
        serve(port, not {"--background", "--no-browser"} & set(sys.argv))
