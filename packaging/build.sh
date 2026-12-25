#!/bin/sh
# Mac: dist/QHutch.app and a zip of it. Linux: dist/QHutch and a tar.gz of it. Needs: python -m pip install pyinstaller
set -e
cd "$(dirname "$0")/.."
version=$(python -c "from studio.brand import VERSION; print(VERSION)")
common="--noconfirm --clean --specpath build --distpath dist --workpath build --add-data ../web:web --add-data ../packaging/app.icns:packaging --exclude-module polars --exclude-module numpy --exclude-module tkinter"
if [ "$(uname)" = Darwin ]; then
  python -m PyInstaller $common --onedir --windowed --name QHutch --icon ../packaging/app.icns --osx-bundle-identifier local.qhutch.app app.py
  plist=dist/QHutch.app/Contents/Info.plist
  plutil -replace CFBundleShortVersionString -string "$version" $plist
  plutil -replace LSUIElement -bool true $plist   # no Dock icon: the page in the browser is the window
  codesign --force --deep --sign - dist/QHutch.app
  codesign --verify --deep --strict dist/QHutch.app
  [ "$(uname -m)" = arm64 ] && kind=M-series || kind=Intel
  ditto -c -k --keepParent dist/QHutch.app "dist/QHutch-Mac-$kind.zip"
else
  python -m PyInstaller $common --onefile --name QHutch app.py
  cp LICENSE dist/
  tar -C dist -czf dist/QHutch-Linux.tar.gz QHutch LICENSE
fi
