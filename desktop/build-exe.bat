@echo off
rem Builds dist\Polybot-One-tap.exe (a single portable exe). Needs Node.js 20+ and internet.
setlocal
cd /d "%~dp0"
set CSC_IDENTITY_AUTO_DISCOVERY=false
call npm install --no-audit --no-fund
if errorlevel 1 goto fail
call npm run dist
if errorlevel 1 goto fail
echo.
echo Done: %~dp0dist\Polybot-One-tap.exe
pause
exit /b 0
:fail
echo.
echo Build failed. Copy the red error text above and send it.
pause
exit /b 1
