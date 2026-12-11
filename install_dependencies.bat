@echo off
set "PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem;C:\Windows\System32\WindowsPowerShell\v1.0;%LOCALAPPDATA%\Microsoft\WindowsApps;%LOCALAPPDATA%\Microsoft\WinGet\Links;%LOCALAPPDATA%\Programs\Streamlink\bin;C:\Program Files\Streamlink\bin;%PATH%"
cd /d "%~dp0"
title Twitcho - Dependency Installer

echo ============================================================
echo   TWITCHO - Automatic Dependency Installer
echo ============================================================
echo Project folder: %CD%
echo.

set "WINGET_EXE=winget"
if exist "%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" set "WINGET_EXE=%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe"

echo [1/4] Checking Python installation...
set "PY_EXE="
python -c "import sys; sys.exit(0)" >nul 2>nul
if %errorlevel% equ 0 set "PY_EXE=python"
if not defined PY_EXE if exist "C:\Windows\py.exe" "C:\Windows\py.exe" -c "import sys; sys.exit(0)" >nul 2>nul && set "PY_EXE=C:\Windows\py.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not defined PY_EXE if exist "C:\Program Files\Python312\python.exe" set "PY_EXE=C:\Program Files\Python312\python.exe"

if not defined PY_EXE echo Python not found. Installing Python 3.12 via WinGet...
if not defined PY_EXE "%WINGET_EXE%" install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY_EXE if exist "C:\Windows\py.exe" set "PY_EXE=C:\Windows\py.exe"
if defined PY_EXE echo Python OK: %PY_EXE%

echo.
echo [2/4] Checking Streamlink...
set "HAS_SL="
streamlink --version >nul 2>nul
if %errorlevel% equ 0 set "HAS_SL=1"
if exist "%LOCALAPPDATA%\Programs\Streamlink\bin\streamlink.exe" set "HAS_SL=1"
if exist "C:\Program Files\Streamlink\bin\streamlink.exe" set "HAS_SL=1"
if exist "C:\Program Files (x86)\Streamlink\bin\streamlink.exe" set "HAS_SL=1"
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\streamlink.exe" set "HAS_SL=1"
if not defined HAS_SL echo Installing Streamlink via WinGet...
if not defined HAS_SL "%WINGET_EXE%" install -e --id Streamlink.Streamlink --accept-package-agreements --accept-source-agreements
if defined HAS_SL echo Streamlink OK.

echo.
echo [3/4] Setting up virtual environment (.venv) and Python packages...
if not defined PY_EXE echo [ERROR] Could not locate Python. Install it from https://www.python.org/downloads/ and check "Add to PATH".
if defined PY_EXE if not exist ".venv\Scripts\python.exe" "%PY_EXE%" -m venv .venv
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -m pip install --upgrade pip
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo.
echo [4/4] Checking / downloading portable mpv to bin\mpv.exe...
set "HAS_MPV="
if exist "%~dp0bin\mpv.exe" set "HAS_MPV=1"
mpv --version >nul 2>nul
if %errorlevel% equ 0 set "HAS_MPV=1"
if not defined HAS_MPV if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" "%~dp0src\install_mpv.py"
if defined HAS_MPV echo mpv OK.

echo.
echo ============================================================
echo   Setup complete! You can now run start_twitcho.bat
echo ============================================================
pause
