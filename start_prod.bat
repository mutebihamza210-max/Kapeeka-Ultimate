@echo off
title Kapeeka Ultimate — Production Mode (Waitress 0.0.0.0)

set "ROOT=D:\Kapeeka Ultimate"
set "WS=%ROOT%\1-student-management\venv\Scripts\waitress-serve.exe"

if not defined DATABASE_URL (
    echo DATABASE_URL is not set. Configure it in the environment before starting the apps.
    exit /b 1
)

start "0. Portal Hub (5005)" /D "%ROOT%\0-portal-hub" cmd /k ""%WS%" --listen=0.0.0.0:5005 app:app"
start "1. SMS (5003)" /D "%ROOT%\1-student-management" cmd /k ""%WS%" --listen=0.0.0.0:5003 app:app"
start "2. Finance (5000)" /D "%ROOT%\2-financial-system" cmd /k ""%WS%" --listen=0.0.0.0:5000 app:app"
start "3. Staff Portal (5002)" /D "%ROOT%\3-staff-portal" cmd /k ""%WS%" --listen=0.0.0.0:5002 app:app"
start "4. Academic (5004)" /D "%ROOT%\4-academic-system" cmd /k ""%WS%" --listen=0.0.0.0:5004 app:app"
start "5. Student Portal (5001)" /D "%ROOT%\5-student-portal" cmd /k ""%WS%" --listen=0.0.0.0:5001 app:app"

timeout /t 4 /nobreak >nul
start "" "http://127.0.0.1:5005"