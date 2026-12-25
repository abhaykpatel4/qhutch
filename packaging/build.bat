@echo off
rem Builds dist\QHutch.exe. Needs: python -m pip install pyinstaller
cd /d "%~dp0.."
python -m PyInstaller --noconfirm --clean --onefile --windowed --name QHutch --icon ..\packaging\app.ico --add-data "..\web;web" --add-data "..\packaging\app.ico;packaging" --exclude-module polars --exclude-module numpy --exclude-module tkinter --specpath build --distpath dist --workpath build app.py
if exist dist\QHutch.exe copy /y dist\QHutch.exe dist\QHutch-Windows.exe >nul
