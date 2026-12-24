@echo off
setlocal
title Claude Usage Tracker
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"
set "LOG=install.log"

rem Already set up and healthy? Then just start.
"%VPY%" -c "import requests, PIL, pystray, tkinter" >nul 2>&1
if not errorlevel 1 goto launch

rem Run each candidate instead of only looking for it: Windows ships a fake
rem "python" that opens the Microsoft Store.
set "PY="
call :try py -3
call :try python
call :try python3
if not defined PY goto nopython

echo Setting up (first run only, about a minute)...
%PY% setup_env.py .venv requirements.txt > "%LOG%" 2>&1
if errorlevel 1 goto failed
"%VPY%" -c "import requests, PIL, pystray, tkinter" >> "%LOG%" 2>&1
if errorlevel 1 goto failed

:launch
if "%~1"=="--setup-only" goto ready
start "" ".venv\Scripts\pythonw.exe" claude_tracker.py %*
echo Claude Usage Tracker is running. Look for the pill in the corner of your screen.
ping -n 4 127.0.0.1 >nul
exit /b 0

:ready
echo Setup OK.
exit /b 0

:try
if defined PY exit /b 0
%* -c "import sys, tkinter, venv; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
if not errorlevel 1 set "PY=%*"
exit /b 0

:nopython
echo.
echo Python 3.9 or newer was not found.
echo Install it from https://www.python.org/downloads/ and run this file again.
echo Or skip Python and download ClaudeTracker.exe:
echo https://github.com/its-abhishek-agarwal/claude-usage-widget/releases/latest
echo.
if not "%~1"=="--setup-only" pause
exit /b 1

:failed
echo.
echo Setup failed. The reason is in install.log in this folder.
echo You can also download ClaudeTracker.exe, which needs no Python:
echo https://github.com/its-abhishek-agarwal/claude-usage-widget/releases/latest
echo.
if not "%~1"=="--setup-only" pause
exit /b 1
