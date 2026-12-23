@echo off
title Kapeeka Ultimate — Restore Backup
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