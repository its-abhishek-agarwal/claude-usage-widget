@echo off
setlocal
title Build ClaudeTracker.exe
cd /d "%~dp0"
set "VPY=.build-venv\Scripts\python.exe"

rem A separate environment, so packages from other projects never end up in the exe.
fc /b requirements-build.txt .build-venv\installed.txt >nul 2>&1
if not errorlevel 1 goto build
py -3.11 setup_env.py .build-venv requirements-build.txt
if errorlevel 1 goto failed
copy /y requirements-build.txt .build-venv\installed.txt >nul
:build
rem A crash has a negative exit code, which "if errorlevel 1" does not see.
"%VPY%" -m unittest discover -s tests || goto failed
"%VPY%" -m PyInstaller ClaudeTracker.spec --clean --noconfirm --log-level WARN
if errorlevel 1 goto failed
"%VPY%" -c "import shutil; shutil.make_archive('dist/ClaudeTracker-extension', 'zip', 'extension')"
if errorlevel 1 goto failed

echo.
echo SUCCESS
echo   dist\ClaudeTracker.exe
echo   dist\ClaudeTracker-extension.zip
certutil -hashfile dist\ClaudeTracker.exe SHA256
exit /b 0

:failed
echo.
echo BUILD FAILED - see the messages above.
exit /b 1
