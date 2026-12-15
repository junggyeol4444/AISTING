@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [AISTING] 파이썬 가상환경을 만들고 필요한 패키지를 설치합니다...
where py >nul 2>nul && (py -3 -m venv .venv-live) || (python -m venv .venv-live)
if errorlevel 1 (
  echo 파이썬 3.10 이상이 필요합니다. https://www.python.org 에서 설치할 때 "Add python.exe to PATH" 를 체크하세요.
  pause
  exit /b 1
)
".venv-live\Scripts\python.exe" -m pip install --upgrade pip
".venv-live\Scripts\python.exe" -m pip install -r requirements-live.txt
if errorlevel 1 (echo 설치 실패. 인터넷 연결을 확인하세요. & pause & exit /b 1)
echo 설치 완료. 이제 "AISTING_LIVE_실행.bat" 을 실행하세요.
pause
