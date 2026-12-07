@echo off
rem Starts the always-on-top one-tap window. Run start.bat (the bot) first.
setlocal
cd /d "%~dp0"
if not exist "node_modules\electron\dist\electron.exe" (
  echo Installing the desktop app, one time only...
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    echo npm install failed. Node.js 20 or newer is needed.
    pause
    exit /b 1
  )
)
start "" "node_modules\electron\dist\electron.exe" .
