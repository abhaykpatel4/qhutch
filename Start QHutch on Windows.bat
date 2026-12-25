@echo off
rem Double-click to start QHutch from its source code. Needs Python 3.9 or newer.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 app.py & goto done)
where python >nul 2>nul && (python app.py & goto done)
echo QHutch needs Python 3.9 or newer. Get it from https://www.python.org/downloads/
:done
pause
