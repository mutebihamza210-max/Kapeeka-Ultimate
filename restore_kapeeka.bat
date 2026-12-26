@echo off
title Kapeeka Ultimate — Legacy SQLite Restore
echo This restores an old SQLite backup only. It does not restore PostgreSQL.
echo For PostgreSQL, extract postgres.dump from the ZIP and restore that file with pgAdmin.
echo WARNING: Stop all running Kapeeka servers first!
pause

set /p BK="Enter full path to backup folder (e.g. D:\Kapeeka Ultimate\backups\backup_20261223_120000): "
if not exist "%BK%\kapeeka.db" (
  echo Invalid backup folder: kapeeka.db not found.
  pause
  exit /b
)

copy /Y "%BK%\kapeeka.db" "D:\Kapeeka Ultimate\kapeeka.db"
if exist "%BK%\shared_photos" (
  xcopy /E /I /Y "%BK%\shared_photos" "D:\Kapeeka Ultimate\shared_photos"
)
echo Restore completed.
pause