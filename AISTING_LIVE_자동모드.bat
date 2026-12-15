@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv-live\Scripts\python.exe" (
  echo 먼저 "AISTING_LIVE_설치.bat" 을 실행하세요.
  pause
  exit /b 1
)
set PYTHONPATH=%~dp0src
echo [AISTING] 자동 스케줄 모드. 프로그램이 꺼지면 30초 뒤 자동으로 다시 켭니다. 완전히 끄려면 이 창을 닫으세요.
:loop
".venv-live\Scripts\python.exe" -m aisting_live --auto
echo [AISTING] 프로그램이 종료됨. 30초 뒤 다시 시작합니다...
timeout /t 30 /nobreak >nul
goto loop
