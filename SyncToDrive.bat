@echo off
chcp 65001 >nul 2>&1
setlocal
set "SRC=%~dp0"
set "DRV=%~1"
set "QUIET=%~2"
rem Accept F, F: or F:\ and normalise all of them to F:
if defined DRV set "DRV=%DRV:~0,1%:"

rem Find the removable drive automatically: look for an existing WorkLog
rem install. On a brand new drive, pass the letter: SyncToDrive.bat G
if not defined DRV (
  echo  Looking for the removable drive ...
  for %%L in (D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    if not defined DRV if exist "%%L:\WorkLog.bat" set "DRV=%%L:"
    if not defined DRV if exist "%%L:\WorkLog\Start.bat" set "DRV=%%L:"
  )
)
if not defined DRV (
  echo.
  echo  Drive not found. Pass the letter explicitly, e.g.: SyncToDrive.bat G
  echo.
  if /i not "%QUIET%"=="silent" pause
  exit /b 1
)
rem `if exist "F:\"` misbehaves in cmd for drive roots; dir is reliable.
dir "%DRV%\" >nul 2>&1
if errorlevel 1 (
  echo  %DRV% is not available. Plug in the drive and try again.
  if /i not "%QUIET%"=="silent" pause
  exit /b 1
)

echo.
echo  Source : %SRC%
echo  Target : %DRV%\WorkLog
echo.
echo  Program files and the bundled Python will be refreshed.
echo  Existing journal data in data\, notes\ and reports\ will NOT be touched.
echo.

if not exist "%DRV%\WorkLog" mkdir "%DRV%\WorkLog"
if not exist "%DRV%\WorkLog\data" mkdir "%DRV%\WorkLog\data"
if not exist "%DRV%\WorkLog\reports" mkdir "%DRV%\WorkLog\reports"
if not exist "%DRV%\WorkLog\notes" mkdir "%DRV%\WorkLog\notes"

set "FAIL="
rem Unlink first: plain `copy /Y` opens the existing file for writing, which
rem some AV / scanner locks refuse even though a fresh create is allowed.
for %%F in (app.py index.html Start.bat InstallReminder.bat SyncToF.bat SyncToDrive.bat) do (
  if exist "%SRC%%%F" (
    if exist "%DRV%\WorkLog\%%F" del /f /q "%DRV%\WorkLog\%%F" >nul 2>&1
    copy /Y "%SRC%%%F" "%DRV%\WorkLog\" >nul
    if errorlevel 1 (
      set "FAIL=1"
      echo  FAILED to copy %%F
    )
  )
)
rem robocopy handles an already-existing target dir; exit codes 0-7 are success.
robocopy "%SRC%python" "%DRV%\WorkLog\python" /E /NFL /NDL /NJH /NJS /NC /NS /NP >nul
if errorlevel 8 (
  set "FAIL=1"
  echo  FAILED to copy the bundled Python
)
robocopy "%SRC%vendor" "%DRV%\WorkLog\vendor" /E /NFL /NDL /NJH /NJS /NC /NS /NP >nul
if errorlevel 8 (
  set "FAIL=1"
  echo  FAILED to copy the editor files in vendor
)
if defined FAIL (
  echo.
  echo  Some files could not be refreshed. Close editors / antivirus scans
  echo  and run this again. Journal data was not affected.
  if /i not "%QUIET%"=="silent" pause
  exit /b 1
)

> "%DRV%\WorkLog.bat" echo @echo off
>> "%DRV%\WorkLog.bat" echo call "%%~dp0WorkLog\Start.bat"

echo  Done. Double-click %DRV%\WorkLog.bat to start WorkLog.
echo  No Python install is required on that PC.
echo.
if /i not "%QUIET%"=="silent" pause
endlocal
