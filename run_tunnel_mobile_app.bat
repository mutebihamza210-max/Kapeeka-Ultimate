@echo off
title EMPS Mobile App (5006) + Cloudflare HTTPS Tunnel
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo Checking Mobile App on port 5006...
powershell -NoProfile -Command "$r=Test-NetConnection 127.0.0.1 -Port 5006 -InformationLevel Quiet; if($r){exit 0}else{exit 1}"
if errorlevel 1 (
    start "6. Mobile App PWA (5006)" /D "%ROOT%\6-mobile-app" cmd /k ""%PY%" app.py"
)

set /a WAITED=0
:wait_for_mobile_app
powershell -NoProfile -Command "$r=Test-NetConnection 127.0.0.1 -Port 5006 -InformationLevel Quiet; if($r){exit 0}else{exit 1}"
if not errorlevel 1 goto mobile_app_ready
if %WAITED% GEQ 30 goto mobile_app_failed
timeout /t 1 /nobreak >nul
set /a WAITED+=1
goto wait_for_mobile_app

:mobile_app_ready

echo ========================================================
echo   Starting Cloudflare HTTPS Tunnel for Mobile App (5006)
echo   Copy the https://*.trycloudflare.com URL shown below:
echo   1. Open it on any phone -> click Install App
echo   2. Paste it into https://www.pwabuilder.com to
echo      generate your Android .aab / .apk for Play Store!
echo ========================================================

if exist "C:\cloudflared\cloudflared.exe" (
    "C:\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:5006
) else (
    cloudflared tunnel --url http://127.0.0.1:5006
)
goto :eof

:mobile_app_failed
echo The Mobile App did not respond on port 5006 after 30 seconds.
echo Check the Mobile App window for a Python startup error.
pause
