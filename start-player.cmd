@echo off
rem ---------------------------------------------------------------
rem  mmusic - local music player
rem  Double-click to start. First run creates .venv automatically.
rem ---------------------------------------------------------------
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" call :bootstrap
if not exist "%PY%" goto :end

title mmusic player
"%PY%" musicdl_web.py %*

echo.
echo Server stopped. Press any key to close this window.
pause >nul
goto :end

:bootstrap
echo [setup] No .venv found, creating one ...
python -m venv .venv || exit /b 1
echo [setup] Installing dependencies (first run takes a few minutes) ...
"%PY%" -m pip install --upgrade pip -q
"%PY%" -m pip install -r requirements.txt || exit /b 1
exit /b 0

:end
endlocal
