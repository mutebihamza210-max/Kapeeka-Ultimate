@echo off
set "APP_ENV=development"
title Kapeeka Ultimate — All Systems Launcher (SQLite)

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

if not exist "%ROOT%\kapeeka.db" (
    echo Initializing primary school database with a one-time random admin password...
    "%PY%" "%ROOT%\init_local_db.py"
    if errorlevel 1 exit /b 1
)

echo ========================================================
echo   Starting Kapeeka Ultimate Connected School System...
echo   Database: SQLite (kapeeka.db + kapeeka_sms.db)
echo   SMS Core at 8080 is an isolated development lab.
echo ========================================================

start "SMS Core Lab (8080)" /D "%ROOT%" cmd /k ""%PY%" sms_master_app.py"
start "0. Portal Hub (5005)" /D "%ROOT%\0-portal-hub" cmd /k ""%PY%" app.py"
start "1. Student Management (5003)" /D "%ROOT%\1-student-management" cmd /k ""%PY%" app.py"
start "3. Staff Portal (5002)" /D "%ROOT%\3-staff-portal" cmd /k ""%PY%" app.py"
start "4. Academic System (5004)" /D "%ROOT%\4-academic-system" cmd /k ""%PY%" app.py"
start "5. Student Portal (5001)" /D "%ROOT%\5-student-portal" cmd /k ""%PY%" app.py"
start "6. Mobile App PWA (5006)" /D "%ROOT%\6-mobile-app" cmd /k ""%PY%" app.py"

echo.
echo Waiting 4 seconds for all servers to start...
timeout /t 4 /nobreak >nul

start "" "http://127.0.0.1:5005"
start "" "http://127.0.0.1:8080/sms/login"
start "" "http://127.0.0.1:5003/login"
start "" "http://127.0.0.1:5002/login"
start "" "http://127.0.0.1:5004/login"
start "" "http://127.0.0.1:5001/login"
start "" "http://127.0.0.1:5006/login"

echo.
echo All 7 services are running. Keep the opened windows open.
timeout /t 3 >nul
