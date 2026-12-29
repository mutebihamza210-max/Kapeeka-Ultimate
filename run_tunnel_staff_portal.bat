@echo off
title Kapeeka Ultimate - Staff Portal + Cloudflare Tunnel
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

start "Staff Portal (5002)" /D "%ROOT%\3-staff-portal" cmd /k ""%PY%" app.py"
timeout /t 3 /nobreak >nul

echo ========================================================
echo   Cloudflare HTTPS Tunnel for Staff Portal on port 5002
echo   Copy the https://*.trycloudflare.com URL shown below.
echo   Staff can open that link and sign in to the portal.
echo   Keep this window and the portal window open.
echo ========================================================

if exist "C:\cloudflared\cloudflared.exe" (
    "C:\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:5002
) else (
    cloudflared tunnel --url http://127.0.0.1:5002
)
