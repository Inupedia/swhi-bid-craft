@echo off
setlocal
cd /d "%~dp0.."
set "BIDCRAFT_FRONTEND_PORT=5180"
set "BIDCRAFT_BACKEND_PORT=8000"
if exist ".local\dev.bat" call ".local\dev.bat"
if exist ".venv\Scripts\python.exe" set "PATH=%CD%\.venv\Scripts;%PATH%"
set "PYTHONUTF8=1"

if /i "%BIDWISE_REMOTE_DB%"=="1" goto start_app
if not exist ".local\pgdata\PG_VERSION" goto start_app
if defined PG_BIN set "PATH=%PG_BIN%;%PATH%"
pg_ctl -D ".local\pgdata" status >nul 2>&1
if not errorlevel 1 goto start_app
pg_ctl -D ".local\pgdata" -l "%CD%\.local\postgres.log" -w start
if errorlevel 1 (
    echo PostgreSQL startup failed. Check .local\postgres.log
    pause
    exit /b 1
)

:start_app
echo http://127.0.0.1:%BIDCRAFT_FRONTEND_PORT%
echo API      http://127.0.0.1:%BIDCRAFT_BACKEND_PORT%/docs
start "water-backend" /D "%CD%\backend" cmd /k python -m uvicorn app.main:app --reload --host 127.0.0.1 --port %BIDCRAFT_BACKEND_PORT%
start "water-frontend" /D "%CD%\frontend" cmd /k npm run dev -- --host 127.0.0.1
endlocal
