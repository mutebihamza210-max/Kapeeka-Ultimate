@echo off
title Kapeeka Ultimate — All Systems Launcher

set "ROOT=D:\Kapeeka Ultimate"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"

if not defined DATABASE_URL (
    echo DATABASE_URL is not set. Configure it in the environment before starting the apps.
    exit /b 1
)

echo ========================================================
echo   Starting Kapeeka Ultimate Connected School System...
echo ========================================================

start "0. Portal Hub (5005)" /D "%ROOT%\0-portal-hub" cmd /k ""%PY%" app.py"
start "1. Student Management (5003)" /D "%ROOT%\1-student-management" cmd /k ""%PY%" app.py"
start "2. Financial System (5000)" /D "%ROOT%\2-financial-system" cmd /k ""%PY%" app.py"
start "3. Staff Portal (5002)" /D "%ROOT%\3-staff-portal" cmd /k ""%PY%" app.py"
start "4. Academic System (5004)" /D "%ROOT%\4-academic-system" cmd /k ""%PY%" app.py"
start "5. Student Portal (5001)" /D "%ROOT%\5-student-portal" cmd /k ""%PY%" app.py"

echo.
echo Waiting 4 seconds for all servers to start...
timeout /t 4 /nobreak >nul

start "" "http://127.0.0.1:5005"
start "" "http://127.0.0.1:5003/login"
start "" "http://127.0.0.1:5000/login"
start "" "http://127.0.0.1:5002/login"
start "" "http://127.0.0.1:5004/login"
start "" "http://127.0.0.1:5001/login"

echo.
echo All 6 services are running. Keep the opened windows open.
timeout /t 3 >nul