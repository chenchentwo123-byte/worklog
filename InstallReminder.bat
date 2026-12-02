@echo off
chcp 65001 >nul 2>&1
setlocal
set "BASE=%~dp0"
echo.
echo  WorkLog - optional daily reminder (18:30)
echo  Creates a scheduled task on THIS computer that opens the journal.
echo  Target: %BASE%Start.bat
echo  Stored on this PC, not on the removable drive.
echo.
set /p OK=Type Y to install, anything else cancels: 
if /i not "%OK%"=="Y" exit /b 0
schtasks /create /tn "WorkLog Daily Reminder" /tr "%BASE%Start.bat" /sc daily /st 18:30 /f
if errorlevel 1 (
  echo.
  echo  Failed. Try running this file as administrator.
) else (
  echo.
  echo  Installed. To remove later, run:
  echo    schtasks /delete /tn "WorkLog Daily Reminder" /f
)
echo.
pause
