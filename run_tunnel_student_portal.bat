@echo off
title Kapeeka Ultimate — Student Portal + Cloudflare Tunnel
set "ROOT=D:\Kapeeka Ultimate"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"

start "Student Portal (5001)" /D "%ROOT%\5-student-portal" cmd /k ""%PY%" app.py"
timeout /t 3 /nobreak >nul

echo Starting Cloudflare HTTPS Tunnel for Student Portal on port 5001...
if exist "C:\cloudflared\cloudflared.exe" (
    "C:\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:5001
) else (
    cloudflared tunnel --url http://127.0.0.1:5001
)