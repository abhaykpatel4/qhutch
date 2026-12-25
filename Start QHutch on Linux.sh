#!/bin/sh
# Run to start QHutch from its source code. Needs Python 3.9 or newer.
cd "$(dirname "$0")" || exit 1
for p in python3 python; do
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then exec "$p" app.py; fi
done
echo "QHutch needs Python 3.9 or newer. Install it with your package manager, then run this file again."
printf "Press Return to close."; read -r _
