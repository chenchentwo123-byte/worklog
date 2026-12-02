@echo off
chcp 65001 >nul 2>&1
setlocal
set "BASE=%~dp0"
set "PY="

rem A different PC may have PYTHONHOME/PYTHONPATH pointing at its own Python.
rem Clear them so the bundled interpreter stays fully self-contained.
set "PYTHONHOME="
set "PYTHONPATH="

rem Portable Python shipped on this drive wins (works on any PC, any drive letter)
if exist "%BASE%python\python.exe" set "PY=%BASE%python\python.exe"
if not defined PY for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY for /d %%D in ("C:\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if not defined PY (
  for /f "delims=" %%P in ('where python 2^>nul') do (
    if not defined PY (
      "%%P" -c "import sys" >nul 2>nul && set "PY=%%P"
    )
  )
)

if not defined PY (
  echo.
  echo  [WorkLog] No usable Python interpreter found.
  echo  Options: install Python 3, or unzip a Windows embeddable Python into
  echo     %BASE%python\
  echo  The WindowsApps python.exe stub is deliberately skipped.
  echo.
  pause
  exit /b 1
)

del "%BASE%port.txt" >nul 2>&1
start "WorkLog Server" /min "%PY%" "%BASE%app.py"

set "PORT="
for /l %%i in (1,1,25) do (
  if not defined PORT (
    if exist "%BASE%port.txt" set /p PORT=<"%BASE%port.txt"
    if not defined PORT timeout /t 1 /nobreak >nul
  )
)
if not defined PORT (
  echo.
  echo  [WorkLog] Server did not start within 25s.
  echo  Check that %BASE%python\python.exe can run on this PC.
  echo  Corporate policies sometimes block executables on removable drives.
  echo.
  pause
  exit /b 1
)
start "" "http://127.0.0.1:%PORT%/"
endlocal
