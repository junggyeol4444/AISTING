@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install_requirements.ps1" %*
set "AISTING_RC=%ERRORLEVEL%"
echo.
pause
exit /b %AISTING_RC%
