@echo off
setlocal enabledelayedexpansion
title Kapeeka Ultimate - PRODUCTION (SQLite)

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"

set "FLASK_ENV=production"
set "FLASK_DEBUG=0"
set "APP_ENV=production"
set "PYTHONUNBUFFERED=1"
set "COOKIE_SECURE=1"

if not defined SECRET_KEY (
    echo [ERROR] Set SECRET_KEY before starting production services.
    exit /b 1
)

set "DEFAULT_PY=python"
if exist "%ROOT%\1-student-management\venv\Scripts\python.exe" set "DEFAULT_PY=%ROOT%\1-student-management\venv\Scripts\python.exe"

echo [1/3] Backing up databases, photos, and private uploads...
"%DEFAULT_PY%" "%ROOT%\backup_sqlite.py"
if errorlevel 1 (
    echo [ERROR] Pre-deployment backup failed.
    exit /b 1
)

echo [2/3] Securing production administrator accounts...
"%DEFAULT_PY%" "%ROOT%\secure_production.py"
if errorlevel 1 (
    echo [ERROR] Production account setup failed.
    exit /b 1
)

echo [3/3] Starting the production portals...
call :launch "0-portal-hub" "5005"
call :launch "1-student-management" "5003"
call :launch "3-staff-portal" "5002"
call :launch "4-academic-system" "5004"
call :launch "5-student-portal" "5001"
call :launch "6-mobile-app" "5006"

echo.
echo ========================================================
echo   All production portals launched (shared kapeeka.db):
echo     Portal Hub:         http://127.0.0.1:5005/
echo     Student Management: http://127.0.0.1:5003/login
echo     Staff Portal:       http://127.0.0.1:5002/login
echo     Academic System:    http://127.0.0.1:5004/login
echo     Student Portal:     http://127.0.0.1:5001/login
echo     Mobile App (PWA):   http://127.0.0.1:5006/login
echo   SMS Core lab (kapeeka_sms.db) is not started in production.
echo ========================================================
echo.
pause
exit /b 0

:launch
set "FOLDER=%~1"
set "PORT=%~2"
set "APP_DIR=%ROOT%\%FOLDER%"
if not exist "%APP_DIR%\app.py" (
    echo [MISSING] "%APP_DIR%\app.py"
    exit /b 1
)
set "PY=%DEFAULT_PY%"
if exist "%APP_DIR%\venv\Scripts\python.exe" set "PY=%APP_DIR%\venv\Scripts\python.exe"
start "%FOLDER% (%PORT%)" /D "%APP_DIR%" cmd /k ""%PY%" app.py"
exit /b 0
