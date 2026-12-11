@echo off
set "PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0;%LOCALAPPDATA%\Microsoft\WindowsApps;%LOCALAPPDATA%\Microsoft\WinGet\Links;%LOCALAPPDATA%\Programs\Streamlink\bin;C:\Program Files\Streamlink\bin;%PATH%"
cd /d "%~dp0"
title Twitcho Launcher

set "READY="
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -c "import PySide6" >nul 2>nul && set "READY=1"

if not defined READY call "%~dp0install_dependencies.bat"
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -c "import PySide6" >nul 2>nul && set "READY=1"

if not defined READY echo [ERROR] Dependencies are not properly installed yet.
if not defined READY pause
if not defined READY exit /b 1

start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py" %*
