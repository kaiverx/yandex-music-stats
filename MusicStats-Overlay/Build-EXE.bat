@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run Start-MusicStats.bat once, then close MusicStats before building.
  pause
  exit /b 1
)
if exist "dist\MusicStats" (
  echo Move the existing dist\MusicStats folder before making a new build.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --only-binary=:all: "pyinstaller>=6.10,<7"
if errorlevel 1 goto fail
dotnet publish "collector\SessionReader.csproj" -c Release -r win-x64 --self-contained true -o "build\reader"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m PyInstaller --onedir --windowed --name MusicStats ui.py
if errorlevel 1 goto fail
xcopy "build\reader\*" "dist\MusicStats\collector\" /I /E /Y /Q >nul
if errorlevel 1 goto fail
if not exist "dist\MusicStats\collector\SessionReader.exe" goto fail
explorer.exe "%~dp0dist\MusicStats"
exit /b 0
:fail
echo Build failed. See above.
pause
exit /b 1
