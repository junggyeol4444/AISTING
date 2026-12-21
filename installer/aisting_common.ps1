# AISTING 설치·빌드 스크립트 공통 함수 (Windows PowerShell 5.1 이상)
# 직접 실행하지 않음: install_requirements.ps1, build_exe.ps1 이 불러서 쓴다.

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest 가 진행 표시 때문에 느려지는 것 방지
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
# 파이썬이 내보내는 글자도 UTF-8 로 맞춘다 (사용자 폴더 이름이 한글이어도 경로가 깨지지 않게)
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

$script:AssumeYes = $false

function Write-Step([string]$Text) { Write-Host ''; Write-Host "==== $Text ====" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "  [완료] $Text" -ForegroundColor Green }
function Write-Info([string]$Text) { Write-Host "  $Text" }
function Write-Skip([string]$Text) { Write-Host "  [건너뜀] $Text" -ForegroundColor DarkGray }
function Write-Warn2([string]$Text) { Write-Host "  [주의] $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "  [실패] $Text" -ForegroundColor Red }

function Test-YesNo([string]$Question, [bool]$Default = $true) {
    if ($script:AssumeYes) { return $Default }
    $hint = '[y/N]'
    if ($Default) { $hint = '[Y/n]' }
    while ($true) {
        $a = Read-Host "  $Question $hint"
        if ([string]::IsNullOrWhiteSpace($a)) { return $Default }
        $a = $a.Trim().ToLower()
        # 한글 입력 상태에서 y/n 을 누르면 ㅛ/ㅜ 가 들어오므로 같이 받는다
        if (@('y', 'yes', 'ㅛ', '네', '예', '응') -contains $a) { return $true }
        if (@('n', 'no', 'ㅜ', '아니', '아니오', '아니요') -contains $a) { return $false }
        Write-Host '  Y 또는 N 으로 답해 주세요.'
    }
}

function Update-SessionPath {
    # 방금 설치한 프로그램이 이 창에서도 바로 보이게 PATH 를 다시 읽는다
    $m = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $u = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($m, $u) | Where-Object { $_ }) -join ';'
}

function Test-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

function Invoke-Winget([string]$Id, [string]$Name, [string[]]$Extra = @()) {
    Write-Info "winget 으로 $Name 설치 중... ('이 앱이 변경을 허용하도록 할까요?' 창이 뜨면 '예')"
    $wargs = @('install', '--id', $Id, '-e', '--source', 'winget',
               '--accept-package-agreements', '--accept-source-agreements') + $Extra
    & winget @wargs
    $code = $LASTEXITCODE
    Update-SessionPath
    return $code
}

function Get-PythonExe([version]$Min = '3.10') {
    # tkinter(실행 화면)까지 되는 파이썬 3.10 이상을 찾는다. 3.12 를 먼저 본다.
    $cands = New-Object System.Collections.Generic.List[string]
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @('-3.12', '-3.13', '-3.11', '-3.10', '-3')) {
            $out = & py $v -c "import sys;print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { $cands.Add((@($out) | Select-Object -Last 1).Trim()) }
        }
    }
    foreach ($c in @(Get-Command python -All -ErrorAction SilentlyContinue)) {
        # WindowsApps 안의 python 은 Microsoft Store 바로가기(진짜 파이썬 아님)
        if ($c.Source -and $c.Source -notlike '*\WindowsApps\*') { $cands.Add($c.Source) }
    }
    foreach ($pat in @("$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe")) {
        Get-ChildItem $pat -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object { $cands.Add($_.FullName) }
    }
    foreach ($exe in ($cands | Select-Object -Unique)) {
        if (-not $exe -or -not (Test-Path $exe)) { continue }
        $ver = & $exe -c "import sys;print('%d.%d.%d' % sys.version_info[:3])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $ver) { continue }
        try { if ([version]((@($ver) | Select-Object -Last 1).Trim()) -lt $Min) { continue } } catch { continue }
        & $exe -c "import tkinter" 2>$null
        if ($LASTEXITCODE -eq 0) { return $exe }
    }
    return $null
}

function Get-OllamaExe {
    Update-SessionPath
    $c = Get-Command ollama -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($p in @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Test-OllamaServer {
    try { Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Get-OllamaModels {
    try { return @((Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models | ForEach-Object { $_.name }) } catch { return @() }
}

function Get-ObsExe {
    foreach ($p in @("$env:ProgramFiles\obs-studio\bin\64bit\obs64.exe", "${env:ProgramFiles(x86)}\obs-studio\bin\64bit\obs64.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

function Test-VBCable {
    try {
        $dev = Get-CimInstance Win32_SoundDevice -ErrorAction Stop | Where-Object { $_.Name -like '*VB-Audio*' }
        return [bool]$dev
    } catch { return $false }
}

function Get-GpuNames {
    try { return @(Get-CimInstance Win32_VideoController -ErrorAction Stop | ForEach-Object { $_.Name }) } catch { return @() }
}

function Get-7zExe {
    foreach ($p in @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    $c = Get-Command 7z -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    return $null
}

function Get-FreeGB([string]$Path) {
    try {
        $root = [IO.Path]::GetPathRoot([IO.Path]::GetFullPath($Path))
        return [math]::Round((New-Object IO.DriveInfo $root).AvailableFreeSpace / 1GB, 1)
    } catch { return -1 }
}

function Save-Download([string]$Url, [string]$Dest, [long]$ExpectedSize = 0) {
    # 큰 파일: Windows 기본 curl.exe 로 받는다 (끊기면 이어받기·재시도)
    if ($ExpectedSize -gt 0 -and (Test-Path $Dest) -and ((Get-Item $Dest).Length -eq $ExpectedSize)) { return $true }
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    $ok = $false
    if (Test-Path $curl) {
        for ($try = 1; $try -le 3 -and -not $ok; $try++) {
            & $curl -L --fail --retry 5 --retry-delay 5 -C - -o $Dest $Url
            $code = $LASTEXITCODE
            $ok = ($code -eq 0)
            if (-not $ok) {
                # 33: 서버가 이어받기를 지원하지 않음 → 처음부터 다시 받는다
                if ($code -eq 33 -and (Test-Path $Dest)) { Remove-Item $Dest -Force -ErrorAction SilentlyContinue }
                Write-Warn2 "내려받기가 끊겼습니다. 다시 시도 ($try/3)"
                Start-Sleep -Seconds 5
            }
        }
    } else {
        try { Invoke-WebRequest -Uri $Url -OutFile $Dest -UseBasicParsing -ErrorAction Stop; $ok = $true } catch { $ok = $false }
    }
    if ($ok -and $ExpectedSize -gt 0) { $ok = ((Get-Item $Dest).Length -eq $ExpectedSize) }
    return $ok
}

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}

function Set-AistingConfig([string]$Root, [string]$Py, [hashtable]$Values) {
    # aisting_live_config.json 의 값을 바꾼다 (프로그램의 설정 코드를 그대로 써서 형식이 깨지지 않게)
    if (-not $Py -or $Values.Count -eq 0) { return $false }
    $tmp = Join-Path $env:TEMP ('aisting_cfg_' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    $valuesFile = Join-Path $tmp 'values.json'
    $codeFile = Join-Path $tmp 'set_config.py'
    Write-Utf8NoBom $valuesFile ($Values | ConvertTo-Json -Compress)
    $code = @'
import json, sys
root, values_file = sys.argv[1], sys.argv[2]
sys.path.insert(0, root + "/src")
from aisting_live import config
cfg_path = root + "/aisting_live_config.json"
with open(values_file, encoding="utf-8-sig") as f:
    values = json.load(f)
cfg = config.load(cfg_path)
for key, value in values.items():
    section, name = key.split(".", 1)
    setattr(getattr(cfg, section), name, value)
config.save(cfg, cfg_path)
'@
    Write-Utf8NoBom $codeFile $code
    & $Py $codeFile $Root $valuesFile
    $ok = ($LASTEXITCODE -eq 0)
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    return $ok
}
