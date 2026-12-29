@echo off
title Kapeeka Ultimate - Academic Centre + Cloudflare Tunnel
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

powershell -NoProfile -Command "$r=Test-NetConnection 127.0.0.1 -Port 5004 -InformationLevel Quiet; if($r){exit 0}else{exit 1}"
if errorlevel 1 (
    start "Academic System (5004)" /D "%ROOT%\4-academic-system" cmd /k ""%PY%" app.py"
    timeout /t 5 /nobreak >nul
)

powershell -NoProfile -Command "$r=Test-NetConnection 127.0.0.1 -Port 5004 -InformationLevel Quiet; if($r){exit 0}else{exit 1}"
if errorlevel 1 goto app_unavailable

echo ========================================================
echo   Cloudflare HTTPS Tunnel for Academic Centre on port 5004
echo   Copy the https://*.trycloudflare.com URL shown below.
echo   Keep this window and the Academic System window open.
echo ========================================================
if exist "C:\cloudflared\cloudflared.exe" (
    "C:\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:5004
) else (
    cloudflared tunnel --url http://127.0.0.1:5004
)
goto :eof

:app_unavailable
echo The Academic System did not respond on port 5004.
echo Check the Academic System window for a Python startup error.
pause
