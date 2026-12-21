@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto ready
py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>nul
if errorlevel 1 goto plain
py -3 -m venv .venv
if errorlevel 1 goto fail
goto ready
:plain
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>nul
if errorlevel 1 goto missing
python -m venv .venv
if errorlevel 1 goto fail
:ready
".venv\Scripts\python.exe" -c "from PyQt5.QtWidgets import QApplication" >nul 2>nul
if not errorlevel 1 goto run
echo Installing Qt for the first run...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto fail
:run
if /I "%~1"=="--overlay" goto overlay
".venv\Scripts\python.exe" ui.py
if errorlevel 1 goto fail
exit /b 0
:overlay
start "MusicStats" ".venv\Scripts\pythonw.exe" ui.py --overlay
if errorlevel 1 goto fail
exit /b 0
:missing
echo Please install 64-bit Python 3.11 or 3.12 from python.org
:fail
echo MusicStats desktop startup failed. See above.
pause
exit /b 1
