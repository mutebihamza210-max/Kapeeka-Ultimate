@echo off
title Kapeeka Ultimate — Backup
set "ROOT=D:\Kapeeka Ultimate"
for /f "tokens=1-4 delims=/ " %%a in ("%date%") do set "D=%%d%%b%%c"
set "T=%time:~0,2%%time:~3,2%%time:~6,2%"
set "T=%T: =0%"
set "DEST=%ROOT%\backups\backup_%D%_%T%"

mkdir "%DEST%" >nul 2>&1
copy /Y "%ROOT%\kapeeka.db" "%DEST%\kapeeka.db" >nul
xcopy /E /I /Y "%ROOT%\shared_photos" "%DEST%\shared_photos" >nul

echo Backup completed at: %DEST%
timeout /t 3 >nul