#!/bin/sh
# Double-click to start QHutch from its source code. Needs Python 3.9 or newer.
cd "$(dirname "$0")" || exit 1
for p in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then exec "$p" app.py; fi
done
echo "QHutch needs Python 3.9 or newer. Get it from https://www.python.org/downloads/ and open this file again."
printf "Press Return to close."; read -r _
