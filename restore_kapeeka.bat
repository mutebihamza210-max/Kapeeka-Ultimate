@echo off
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
title Kapeeka Ultimate — SQLite Restore
echo WARNING: Stop all running Kapeeka servers before restoring!
pause

set /p BK="Enter the full path to the backup folder under %ROOT%\backups: "
if not exist "%BK%\kapeeka.db" (
  echo Invalid backup folder: kapeeka.db not found.
  pause
  exit /b 1
)

copy /Y "%BK%\kapeeka.db" "%ROOT%\kapeeka.db"
if exist "%BK%\kapeeka_sms.db" (
  copy /Y "%BK%\kapeeka_sms.db" "%ROOT%\kapeeka_sms.db"
)
if exist "%BK%\shared_photos" (
  xcopy /E /I /Y "%BK%\shared_photos" "%ROOT%\shared_photos"
)
set "PRIVATE_TARGET=%PRIVATE_UPLOAD_DIR%"
if not defined PRIVATE_TARGET set "PRIVATE_TARGET=%ROOT%\private_uploads"
if exist "%BK%\private_uploads" (
  xcopy /E /I /Y "%BK%\private_uploads" "%PRIVATE_TARGET%"
)
echo SQLite restore completed.
pause
