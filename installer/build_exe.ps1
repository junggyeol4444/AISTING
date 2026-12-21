# AISTING 새 방송 엔진 EXE 빌드 (Windows PowerShell 5.1 이상)
# 실행: AISTING_EXE_빌드.bat 더블클릭
# 결과: dist\AISTING_LIVE\AISTING_LIVE.exe  (dist\AISTING_LIVE 폴더째로 다른 PC에 복사해서 써도 됨)
# 옵션: -Yes (묻지 않고 기본값으로 진행)
param([switch]$Yes)

. (Join-Path $PSScriptRoot 'aisting_common.ps1')
$script:AssumeYes = [bool]$Yes
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Stop-Build([string]$Text) {
    Write-Fail $Text
    exit 1
}

Write-Host ''
Write-Host '  AISTING EXE 빌드' -ForegroundColor Cyan
if ($env:OS -ne 'Windows_NT') { Stop-Build 'Windows 에서만 실행할 수 있습니다.' }

# ---- 1. 파이썬 ----
Write-Step '1/5 파이썬 확인'
$py = Get-PythonExe
if (-not $py) { Stop-Build '파이썬 3.10 이상(tkinter 포함)이 없습니다. 먼저 AISTING_필요프로그램_자동설치.bat 을 실행하세요.' }
Write-Ok "파이썬: $py"

# ---- 2. 빌드용 가상환경과 패키지 ----
Write-Step '2/5 빌드 도구 준비 (.venv-build)'
$venv = Join-Path $Root '.venv-build'
$vpy = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $vpy)) {
    & $py -m venv $venv
    if (-not (Test-Path $vpy)) { Stop-Build '빌드용 가상환경을 만들지 못했습니다.' }
}
& $vpy -m pip install --upgrade pip --quiet --disable-pip-version-check
& $vpy -m pip install -r (Join-Path $Root 'requirements-live.txt') 'pyinstaller>=6.11,<7' --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Stop-Build '패키지 설치 실패 (인터넷 연결 확인)' }
Write-Ok '빌드 도구 준비됨'

# ---- 3. 빌드 전 점검 (소스 상태) ----
Write-Step '3/5 빌드 전 자체 점검'
$env:PYTHONPATH = Join-Path $Root 'src'
$checkDir = Join-Path $env:TEMP 'aisting_precheck'
New-Item -ItemType Directory -Force -Path $checkDir | Out-Null
Push-Location $checkDir
& $vpy -m aisting_live --selftest
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { Stop-Build '빌드 전 점검에서 문제가 나왔습니다. 위 FAIL 줄을 확인하세요.' }

# ---- 4. EXE 빌드 ----
Write-Step '4/5 EXE 빌드 (몇 분 걸립니다)'
$dist = Join-Path $Root 'dist\AISTING_LIVE'
$exe = Join-Path $dist 'AISTING_LIVE.exe'
# 이전 빌드 폴더에 사용자 설정·기록이 있으면 지우기 전에 보관
$keep = Join-Path $env:TEMP ('aisting_keep_' + [guid]::NewGuid().ToString('N'))
foreach ($name in @('aisting_live_config.json', 'aisting_live_data')) {
    $p = Join-Path $dist $name
    if (Test-Path $p) {
        New-Item -ItemType Directory -Force -Path $keep | Out-Null
        Move-Item $p (Join-Path $keep $name) -Force
    }
}
& $vpy -m PyInstaller --noconfirm --clean (Join-Path $Root 'aisting_live.spec')
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $exe)) { Stop-Build 'EXE 빌드 실패. 위 오류를 확인하세요.' }
if (Test-Path $keep) {
    Get-ChildItem $keep | ForEach-Object { Move-Item $_.FullName (Join-Path $dist $_.Name) -Force }
    Remove-Item $keep -Recurse -Force -ErrorAction SilentlyContinue
    Write-Info '이전 빌드의 설정·기록을 그대로 옮겨 놓았습니다.'
}
Write-Ok "빌드됨: $exe"

# 함께 쓰는 파일: 사용법, 자동 모드 실행 파일
Copy-Item (Join-Path $Root 'AISTING_LIVE_사용법.txt') $dist -Force -ErrorAction SilentlyContinue
$autoBat = @(
    '@echo off',
    'chcp 65001 >nul',
    'cd /d "%~dp0"',
    'echo [AISTING] 자동 스케줄 모드. 실행 화면이 꺼지면 30초 뒤 자동으로 다시 켭니다.',
    'echo [AISTING] 완전히 끄려면 이 창을 닫으세요.',
    ':loop',
    'start "" /wait "%~dp0AISTING_LIVE.exe" --auto-gui',
    'echo [AISTING] 프로그램이 종료됨. 30초 뒤 다시 시작합니다...',
    'timeout /t 30 /nobreak >nul',
    'goto loop'
) -join "`r`n"
Write-Utf8NoBom (Join-Path $dist 'AISTING_LIVE_자동모드.bat') ($autoBat + "`r`n")

# 지금 쓰는 설정을 EXE 폴더로 (API 키가 들어 있을 수 있어 물어보고 복사)
$srcCfg = Join-Path $Root 'aisting_live_config.json'
$dstCfg = Join-Path $dist 'aisting_live_config.json'
if ((Test-Path $srcCfg) -and -not (Test-Path $dstCfg)) {
    if (Test-YesNo '지금 쓰는 설정(aisting_live_config.json, API 키 포함)을 EXE 폴더로 복사할까요?' $true) {
        Copy-Item $srcCfg $dstCfg -Force
        Write-Ok '설정 복사함 (EXE 폴더를 남에게 줄 때는 이 파일을 빼세요)'
    }
}

# ---- 5. EXE 자체 점검 ----
Write-Step '5/5 EXE 자체 점검'
$result = Join-Path $dist 'aisting_selftest.txt'
Remove-Item $result -ErrorAction SilentlyContinue
# Start-Process -Wait -PassThru 는 종료 코드를 빈 값으로 줄 때가 있어, 핸들을 먼저 잡고 직접 기다린다
$proc = Start-Process -FilePath $exe -ArgumentList '--selftest' -WorkingDirectory $dist -PassThru
$null = $proc.Handle
$proc.WaitForExit()
$exitCode = $proc.ExitCode
$okText = $false
if (Test-Path $result) {
    $lines = @(Get-Content $result -Encoding UTF8)
    $lines | ForEach-Object { Write-Host "  $_" }
    $okText = [bool]($lines | Where-Object { $_ -like '*결과: 문제 없음*' })
}
Remove-Item $result -ErrorAction SilentlyContinue
if ($exitCode -ne 0 -or -not $okText) { Stop-Build "EXE 자체 점검 실패 (종료 코드 $exitCode)" }

Write-Step '완료'
Write-Ok "EXE: $exe"
Write-Info '실행: dist\AISTING_LIVE\AISTING_LIVE.exe 더블클릭'
Write-Info '자동 스케줄 모드: dist\AISTING_LIVE\AISTING_LIVE_자동모드.bat'
Write-Info '다른 PC로 옮길 때는 dist\AISTING_LIVE 폴더 전체를 복사하세요. (_internal 폴더가 꼭 같이 있어야 함)'
Write-Info 'Windows 보안이 "알 수 없는 앱"이라고 막으면 "추가 정보 → 실행"을 누르세요. (직접 빌드한 EXE 라 서명이 없음)'
exit 0
