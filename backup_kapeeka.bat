@echo off
title Kapeeka Ultimate — PostgreSQL Backup
set "ROOT=D:\Kapeeka Ultimate"
set "PY=%ROOT%\1-student-management\venv\Scripts\python.exe"

if not defined DATABASE_URL (
    echo DATABASE_URL is not set. Configure it in the environment before backing up.
    exit /b 1
)

"%PY%" "%ROOT%\cloud_backup.py"
if errorlevel 1 (
    echo PostgreSQL backup failed.
    exit /b 1
)
echo PostgreSQL backup completed.