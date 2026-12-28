@echo off
rem SUTRA: one-command launcher for Windows. Double-click this file.
setlocal
cd /d "%~dp0"
title SUTRA
if "%PORT%"=="" set PORT=8000

if not exist backend\main.py goto not_extracted

rem ---- Find Python 3.11 or newer
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_python
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY goto no_python

:have_python
set "VPY=.venv\Scripts\python.exe"
if exist %VPY% goto have_venv
echo Setting up. This happens once and takes a minute or two.
%PY% -m venv .venv
if errorlevel 1 goto failed

:have_venv
%VPY% -c "import sys" >nul 2>nul
if errorlevel 1 goto broken_venv
fc /b requirements.txt .venv\installed.txt >nul 2>nul
if not errorlevel 1 goto have_packages
echo Installing packages.
if not exist wheels goto online
%VPY% -m pip install --quiet --disable-pip-version-check --no-index --find-links wheels -r requirements-windows.txt
if not errorlevel 1 goto installed
echo The included packages do not fit this Python version. Downloading them instead.
:online
%VPY% -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
:installed
copy /y requirements.txt .venv\installed.txt >nul

:have_packages
if not exist frontend\dist\index.html goto no_ui

rem ---- Local demo only: give the made-up demo users a known password
if /i "%SUTRA_DEMO_MODE%"=="false" goto real_data
if /i "%SUTRA_ENV%"=="production" goto real_data
if not exist data\knowledge_graph.db if "%SUTRA_ADMIN_PASSWORD%"=="" set "SUTRA_ADMIN_PASSWORD=SutraDemo2026"

echo.
echo   Sign in as manager@sutra.local, password SutraDemo2026 unless you chose another one.
echo   Other demo users: rep.south, rep.west, reviewer, analyst and admin, all @sutra.local
:real_data
echo.
echo   SUTRA is starting at http://127.0.0.1:%PORT%
echo   Your browser will open by itself. Keep this window open while you use the app.
echo   To stop, press Ctrl+C or close this window.
echo.
start "" /b %VPY% scripts\open_browser.py %PORT%
%VPY% -m uvicorn backend.main:app --host 127.0.0.1 --port %PORT%
echo.
echo SUTRA has stopped. If it stopped by itself, the reason is above.
echo If port %PORT% is in use, close the other SUTRA window, or type:  set PORT=8010  and then  run.bat
pause
exit /b 0

:not_extracted
echo Please extract the zip first: right-click it, choose Extract All, then run run.bat in the new folder.
pause
exit /b 1

:no_python
echo Python 3.11 or newer is needed and was not found.
echo 1. Download Python 3.12 or 3.13 from https://www.python.org/downloads/
echo 2. In the installer, tick "Add python.exe to PATH".
echo 3. Run this file again.
pause
exit /b 1

:broken_venv
echo The .venv folder does not work here. It may come from another computer.
echo Delete the .venv folder and run this file again.
pause
exit /b 1

:no_ui
echo The folder frontend\dist is missing. Run these two lines, then run.bat again:
echo   cd frontend
echo   npm install ^&^& npm run build
pause
exit /b 1

:failed
echo.
echo Setup did not finish. The reason is above. Check the internet connection and try again.
pause
exit /b 1
