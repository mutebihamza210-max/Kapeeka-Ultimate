@echo off
title Kapeeka Ultimate — SQLite Backup
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%ROOT%\backup_sqlite.py"
if errorlevel 1 (
    echo SQLite backup failed.
    exit /b 1
)
echo SQLite backup completed.
