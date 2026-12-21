# AISTING 새 방송 엔진을 돌리는 데 필요한 프로그램 자동 설치 (Windows PowerShell 5.1 이상)
# 실행: AISTING_필요프로그램_자동설치.bat 더블클릭
# 설치하는 것 (이미 있으면 건너뜀, 하나씩 물어봄)
#   - 파이썬 3.12          : 프로그램 실행·EXE 빌드용
#   - Ollama + AI 모델      : 내 PC에서 도는 AI 두뇌 (모델 qwen2.5:7b 약 4.7GB)
#   - OBS Studio            : 방송 송출
#   - VB-CABLE              : 가상 오디오 케이블 (AI 목소리를 OBS·아바타 프로그램으로 보냄)
#   - GPT-SoVITS (선택)     : 내 목소리 학습·음성 (약 8.2GB 받아서 14.1GB로 풀림, NVIDIA 그래픽카드 필요)
# 옵션: -Yes (묻지 않고 기본값으로 진행)  -NoGptSovits (GPT-SoVITS 건너뜀)  -GptSovitsRoot C:\폴더 (풀 위치, 기본 C:\AISTING)
#       -CheckOnly (설치하지 않고 지금 상태만 보기)
param(
    [switch]$Yes,
    [switch]$CheckOnly,
    [switch]$NoGptSovits,
    [string]$GptSovitsRoot = ''
)

. (Join-Path $PSScriptRoot 'aisting_common.ps1')
$script:AssumeYes = [bool]$Yes
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not $GptSovitsRoot) { $GptSovitsRoot = Join-Path $env:SystemDrive 'AISTING' }
try { Start-Transcript -Path (Join-Path $Root 'aisting_install_log.txt') -Append | Out-Null } catch {}

# ---- 확인된 설치 정보 (2026-12-17 확인) ----
$ModelName = 'qwen2.5:7b'
$PythonUrl = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
$PythonSize = 26964224
$PythonArgs = @('/quiet', 'InstallAllUsers=0', 'InstallLauncherAllUsers=0', 'PrependPath=1',
                'Include_launcher=1', 'Include_tcltk=1', 'Include_pip=1')
$OllamaUrl = 'https://ollama.com/download/OllamaSetup.exe'
$VBCableUrl = 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip'
$VBCableSha = 'b950e39f01af1d04ea623c8f6d8eb9b6ea5c477c637295fabf20631c85116bfb'
$SevenZrUrl = 'https://www.7-zip.org/a/7zr.exe'
$GsvBase = 'https://huggingface.co/lj1995/GPT-SoVITS-windows-package/resolve/main/'
$GsvPackages = @{
    normal   = @{ File = 'GPT-SoVITS-v2pro-20250604.7z'; Folder = 'GPT-SoVITS-v2pro-20250604'
                  Size = 8185086602; Sha = 'bd60d0796553ff05d8568136e199c13e0dc22ebe2ed24273134e34ed6f215cd6' }
    nvidia50 = @{ File = 'GPT-SoVITS-v2pro-20250604-nvidia50.7z'; Folder = 'GPT-SoVITS-v2pro-20250604-nvidia50'
                  Size = 8835144925; Sha = '97b4edcd451c42357db7e26e6c1c877ca5d85144fe97beaff6d7005d35bee008' }
}

$results = New-Object System.Collections.Generic.List[object]
function Add-Result([string]$Name, [string]$Status, [string]$Note = '') {
    $results.Add([pscustomobject]@{ '항목' = $Name; '결과' = $Status; '비고' = $Note })
}
$failed = 0
$needReboot = $false

function Find-GsvDir {
    foreach ($p in $GsvPackages.Values) {
        $d = Join-Path $GptSovitsRoot $p.Folder
        if (Test-Path (Join-Path $d 'go-webui.bat')) { return $d }
    }
    return $null
}

Write-Host ''
Write-Host '  AISTING 필요 프로그램 자동 설치' -ForegroundColor Cyan
Write-Host '  (이미 설치된 것은 건너뛰고, 설치할 것은 하나씩 물어봅니다)'
if ($env:OS -ne 'Windows_NT') { Write-Fail 'Windows 에서만 실행할 수 있습니다.'; exit 1 }

# ---- 지금 상태 ----
Write-Step '지금 상태 확인'
$hasWinget = Test-Winget
$py = Get-PythonExe
$ollama = Get-OllamaExe
$obs = Get-ObsExe
$cable = Test-VBCable
$gpus = Get-GpuNames
$hasNvidia = (@($gpus | Where-Object { $_ -match 'NVIDIA' }).Count -gt 0)
$isRtx50 = (@($gpus | Where-Object { $_ -match 'RTX\s*50\d\d' }).Count -gt 0)
$gsvDir = Find-GsvDir

function Show-State([string]$Name, $Value, [string]$Detail = '') {
    if ($Value) { Write-Host ("  {0,-22} 있음 {1}" -f $Name, $Detail) -ForegroundColor Green }
    else { Write-Host ("  {0,-22} 없음" -f $Name) -ForegroundColor Yellow }
}
Show-State 'winget(설치 도구)' $hasWinget
Show-State '파이썬 3.10 이상' $py $py
Show-State 'Ollama(AI 두뇌)' $ollama
Show-State 'OBS Studio' $obs
Show-State '가상 오디오 케이블' $cable
Show-State 'GPT-SoVITS(내 목소리)' $gsvDir $gsvDir
$gpuText = (@($gpus) -join ', ')
if (-not $gpuText) { $gpuText = '(확인 못 함)' }
Write-Host "  그래픽카드: $gpuText"
if ($CheckOnly) {
    Write-Info '(-CheckOnly: 상태만 확인하고 끝냅니다)'
    try { Stop-Transcript | Out-Null } catch {}
    exit 0
}
if (-not $hasWinget) {
    Write-Warn2 'winget 이 없습니다. 파이썬·Ollama·가상 케이블·GPT-SoVITS 는 공식 사이트에서 직접 받아 설치하고,'
    Write-Warn2 'OBS 는 자동 설치할 수 없습니다. (Microsoft Store 의 "앱 설치 관리자"를 설치하면 winget 이 생깁니다)'
}

# ---- 고르기 ----
Write-Step '설치할 것 고르기'
$doPython = $false; $doOllama = $false; $doModel = $false; $doObs = $false; $doCable = $false; $doGsv = $false
if (-not $py) { $doPython = Test-YesNo '파이썬 3.12 를 설치할까요? (프로그램 실행·EXE 빌드에 필요)' $true }
if (-not $ollama) { $doOllama = Test-YesNo 'Ollama(내 PC에서 도는 AI 두뇌)를 설치할까요? (클라우드 AI만 쓸 거면 N)' $true }
if ($ollama -or $doOllama) {
    $haveModel = (Test-OllamaServer) -and ((Get-OllamaModels) -contains $ModelName)
    if ($haveModel) { Write-Skip "AI 모델 $ModelName 은 이미 있음" }
    else { $doModel = Test-YesNo "AI 모델 $ModelName 을 내려받을까요? (약 4.7GB)" $true }
}
if (-not $obs) {
    if ($hasWinget) { $doObs = Test-YesNo 'OBS Studio(방송 송출)를 설치할까요?' $true }
    else { Write-Skip 'OBS 는 winget 이 없어 자동 설치 불가 → https://obsproject.com 에서 설치' }
}
if (-not $cable) { $doCable = Test-YesNo '가상 오디오 케이블(VB-CABLE)을 설치할까요? (AI 목소리를 방송으로 보낼 때 필요)' $true }
if (-not $gsvDir -and -not $NoGptSovits) {
    Write-Info 'GPT-SoVITS: 내 목소리를 학습시켜 AI가 내 목소리로 말하게 하는 프로그램입니다.'
    Write-Info '  내려받기 약 8.2GB, 풀면 약 14.1GB, 설치하는 동안 빈 공간 25GB 이상 필요.'
    if (-not $hasNvidia) { Write-Warn2 'NVIDIA 그래픽카드가 보이지 않습니다. 목소리 학습은 NVIDIA 그래픽카드가 있어야 제대로 됩니다.' }
    $doGsv = Test-YesNo "GPT-SoVITS 를 $GptSovitsRoot 에 설치할까요?" $hasNvidia
}
$setOutput = $false
if ($cable -or $doCable) {
    $setOutput = Test-YesNo 'AISTING 목소리를 가상 케이블(CABLE Input)로 보내도록 설정할까요? (방송에 목소리를 보내려면 필요)' $true
}

# ---- 파이썬 ----
if ($doPython) {
    Write-Step '파이썬 3.12 설치'
    if ($hasWinget) {
        $null = Invoke-Winget 'Python.Python.3.12' '파이썬 3.12' @('--scope', 'user', '--override', ($PythonArgs -join ' '))
    } else {
        $inst = Join-Path $env:TEMP 'python-3.12.10-amd64.exe'
        if (Save-Download $PythonUrl $inst $PythonSize) {
            Write-Info '설치 중...'
            Start-Process -FilePath $inst -ArgumentList $PythonArgs -Wait | Out-Null
        }
    }
    Update-SessionPath
    $py = Get-PythonExe
    if ($py) { Write-Ok "파이썬: $py"; Add-Result '파이썬' '설치함' $py }
    else { Write-Fail '파이썬을 찾지 못했습니다. 이 창을 닫고 다시 실행해 보세요.'; Add-Result '파이썬' '실패' '다시 실행 필요'; $failed++ }
} elseif ($py) { Add-Result '파이썬' '이미 있음' $py }

# ---- 실행용 파이썬 패키지 (.venv-live) ----
if ($py) {
    Write-Step '프로그램 실행용 파이썬 패키지'
    $venvPy = Join-Path $Root '.venv-live\Scripts\python.exe'
    if (-not (Test-Path $venvPy)) { & $py -m venv (Join-Path $Root '.venv-live') }
    if (Test-Path $venvPy) {
        & $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check
        & $venvPy -m pip install -r (Join-Path $Root 'requirements-live.txt') --disable-pip-version-check
        if ($LASTEXITCODE -eq 0) { Write-Ok '패키지 설치 완료 (.venv-live)'; Add-Result '파이썬 패키지' '설치함' '.venv-live' }
        else { Write-Fail '패키지 설치 실패 (인터넷 연결 확인)'; Add-Result '파이썬 패키지' '실패' ''; $failed++ }
    } else { Write-Fail '가상환경을 만들지 못했습니다.'; Add-Result '파이썬 패키지' '실패' 'venv'; $failed++ }
}

# ---- Ollama ----
if ($doOllama) {
    Write-Step 'Ollama(AI 두뇌) 설치'
    if ($hasWinget) {
        $null = Invoke-Winget 'Ollama.Ollama' 'Ollama'
    } else {
        $inst = Join-Path $env:TEMP 'OllamaSetup.exe'
        Write-Info '내려받는 중 (약 2GB)...'
        if (Save-Download $OllamaUrl $inst) {
            Write-Info '설치 중...'
            Start-Process -FilePath $inst -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait | Out-Null
        }
    }
    $ollama = Get-OllamaExe
    if ($ollama) { Write-Ok "Ollama: $ollama"; Add-Result 'Ollama' '설치함' '' }
    else { Write-Fail 'Ollama 를 찾지 못했습니다.'; Add-Result 'Ollama' '실패' ''; $failed++ }
} elseif ($ollama) { Add-Result 'Ollama' '이미 있음' '' }

if ($doModel -and $ollama) {
    Write-Step "AI 모델 $ModelName 내려받기 (약 4.7GB)"
    if (-not (Test-OllamaServer)) {
        Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
        for ($i = 0; $i -lt 30 -and -not (Test-OllamaServer); $i++) { Start-Sleep -Seconds 1 }
    }
    & $ollama pull $ModelName
    if ($LASTEXITCODE -eq 0) { Write-Ok "AI 모델 $ModelName 준비됨"; Add-Result 'AI 모델' '받음' $ModelName }
    else { Write-Fail 'AI 모델 내려받기 실패 (다시 실행하면 이어받음)'; Add-Result 'AI 모델' '실패' $ModelName; $failed++ }
}

# ---- OBS ----
if ($doObs) {
    Write-Step 'OBS Studio 설치'
    $null = Invoke-Winget 'OBSProject.OBSStudio' 'OBS Studio'
    $obs = Get-ObsExe
    if ($obs) { Write-Ok "OBS: $obs"; Add-Result 'OBS Studio' '설치함' '' }
    else { Write-Fail 'OBS 를 찾지 못했습니다.'; Add-Result 'OBS Studio' '실패' ''; $failed++ }
} elseif ($obs) { Add-Result 'OBS Studio' '이미 있음' '' }

# ---- 가상 오디오 케이블 ----
if ($doCable) {
    Write-Step '가상 오디오 케이블(VB-CABLE) 설치'
    Write-Info 'VB-CABLE 은 VB-Audio 의 기부형 무료 프로그램입니다. 설치하면 VB-Audio 사용 약관에 동의하는 것입니다.'
    $work = Join-Path $env:TEMP 'aisting_vbcable'
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    $zip = Join-Path $work 'VBCABLE_Driver_Pack45.zip'
    if (Save-Download $VBCableUrl $zip) {
        $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $VBCableSha) { Write-Warn2 '공식 사이트의 파일이 바뀐 것 같습니다(확인한 파일과 다름). 공식 주소에서 받은 파일로 계속합니다.' }
        Expand-Archive -Path $zip -DestinationPath $work -Force
        $setup = Join-Path $work 'VBCABLE_Setup_x64.exe'
        if (-not [Environment]::Is64BitOperatingSystem) { $setup = Join-Path $work 'VBCABLE_Setup.exe' }
        Write-Info '1) "이 앱이 변경을 허용하도록 할까요?" → 예'
        Write-Info '2) Windows 보안 "이 장치 소프트웨어를 설치하시겠습니까?" → 설치  (드라이버라서 이 창은 꼭 직접 눌러야 합니다)'
        try {
            Start-Process -FilePath $setup -ArgumentList '-i', '-h' -Verb RunAs -Wait -ErrorAction Stop | Out-Null
            Start-Sleep -Seconds 3
            $cable = Test-VBCable
            $needReboot = $true
            if ($cable) { Write-Ok '가상 오디오 케이블 설치됨 (재부팅 필요)'; Add-Result '가상 오디오 케이블' '설치함' '재부팅 필요' }
            else { Write-Warn2 '아직 장치가 안 보입니다. 재부팅한 뒤 다시 실행해서 확인하세요.'; Add-Result '가상 오디오 케이블' '확인 필요' '재부팅 후 확인' }
        } catch {
            Write-Fail '관리자 권한을 받지 못해 설치하지 못했습니다.'; Add-Result '가상 오디오 케이블' '실패' '관리자 권한'; $failed++
        }
    } else { Write-Fail '내려받기 실패'; Add-Result '가상 오디오 케이블' '실패' '내려받기'; $failed++ }
} elseif ($cable) { Add-Result '가상 오디오 케이블' '이미 있음' '' }

# ---- GPT-SoVITS ----
if ($doGsv) {
    Write-Step 'GPT-SoVITS(내 목소리) 설치'
    $variant = 'normal'
    if ($isRtx50) { $variant = 'nvidia50'; Write-Info 'RTX 50 시리즈 그래픽카드용 패키지를 받습니다.' }
    $pkg = $GsvPackages[$variant]
    New-Item -ItemType Directory -Force -Path $GptSovitsRoot | Out-Null
    $free = Get-FreeGB $GptSovitsRoot
    $archive = Join-Path $GptSovitsRoot $pkg.File
    $haveArchive = (Test-Path $archive) -and ((Get-Item $archive).Length -eq $pkg.Size)
    if (-not $haveArchive -and $free -ge 0 -and $free -lt 25) {
        Write-Fail "빈 공간이 부족합니다 (지금 $free GB, 25GB 이상 필요). -GptSovitsRoot 로 다른 드라이브를 지정할 수 있습니다."
        Add-Result 'GPT-SoVITS' '실패' "빈 공간 $free GB"; $failed++
    } else {
        $sevenZip = Get-7zExe
        if (-not $sevenZip -and $hasWinget) { $null = Invoke-Winget '7zip.7zip' '7-Zip(압축 풀기)'; $sevenZip = Get-7zExe }
        if (-not $sevenZip) {
            $sevenZr = Join-Path $GptSovitsRoot '7zr.exe'   # 7-Zip 공식 단독 실행 파일(.7z 전용)
            if (Save-Download $SevenZrUrl $sevenZr) { $sevenZip = $sevenZr }
        }
        $gb = [math]::Round($pkg.Size / 1GB, 1)
        Write-Info "내려받는 중: $($pkg.File) (약 $gb GB). 인터넷 속도에 따라 오래 걸립니다. 중간에 끊겨도 다시 실행하면 이어받습니다."
        if (-not $sevenZip) {
            Write-Fail '압축 풀기 프로그램(7-Zip)을 준비하지 못했습니다.'; Add-Result 'GPT-SoVITS' '실패' '7-Zip'; $failed++
        } elseif (Save-Download ($GsvBase + $pkg.File + '?download=true') $archive $pkg.Size) {
            Write-Info '받은 파일이 깨지지 않았는지 검사하는 중 (1~3분)...'
            $hash = (Get-FileHash $archive -Algorithm SHA256).Hash.ToLower()
            if ($hash -ne $pkg.Sha) {
                Write-Fail '받은 파일이 손상됐습니다. 지우고 다음에 다시 받습니다.'
                Remove-Item $archive -Force -ErrorAction SilentlyContinue
                Add-Result 'GPT-SoVITS' '실패' '파일 손상'; $failed++
            } else {
                Write-Info '압축 푸는 중 (10분 이상 걸릴 수 있습니다)...'
                & $sevenZip x $archive "-o$GptSovitsRoot" -y -bso0 -bsp1   # 진행률만 표시
                $unzipCode = $LASTEXITCODE
                $gsvDir = Find-GsvDir
                if ($unzipCode -eq 0 -and $gsvDir) {
                    Remove-Item $archive -Force -ErrorAction SilentlyContinue   # 다 풀었으니 받은 압축 파일은 지워서 공간 확보
                    Write-Ok "GPT-SoVITS: $gsvDir"; Add-Result 'GPT-SoVITS' '설치함' $gsvDir
                } else { Write-Fail '압축 풀기 실패'; Add-Result 'GPT-SoVITS' '실패' '압축 풀기'; $failed++ }
            }
        } else { Write-Fail '내려받기 실패 (다시 실행하면 이어받음)'; Add-Result 'GPT-SoVITS' '실패' '내려받기'; $failed++ }
    }
} elseif ($gsvDir) { Add-Result 'GPT-SoVITS' '이미 있음' $gsvDir }

# ---- AISTING 설정에 반영 ----
$values = @{}
if ($setOutput) { $values['voice.output_device'] = 'CABLE Input' }
if ($gsvDir) { $values['voice.gptsovits_dir'] = $gsvDir }
if ($values.Count -gt 0) {
    Write-Step 'AISTING 설정에 반영'
    if ($py -and (Set-AistingConfig $Root $py $values)) {
        Write-Ok ('aisting_live_config.json: ' + (($values.Keys | Sort-Object) -join ', '))
    } else { Write-Warn2 '설정 파일에 반영하지 못했습니다. 실행 화면의 설정 탭에서 직접 넣어 주세요.' }
}

# ---- 결과 ----
Write-Step '결과'
if ($results.Count -gt 0) { $results | Format-Table -AutoSize | Out-String -Width 200 | Write-Host }
Write-Host '  다음에 할 일' -ForegroundColor Cyan
if ($needReboot) { Write-Warn2 '가상 오디오 케이블을 설치했습니다. 컴퓨터를 다시 시작해야 쓸 수 있습니다.' }
if ($obs) {
    Write-Info 'OBS 원격 제어 켜기 (AISTING 이 OBS 방송을 켜고 끄려면 필요):'
    Write-Info '  OBS 실행 → 도구(Tools) → WebSocket 서버 설정 → "WebSocket 서버 사용" 체크 → 적용'
    Write-Info '  → "연결 정보 표시"의 비밀번호를 AISTING 설정 탭 [OBS] 비밀번호 칸에 넣고 "OBS 자동 시작/종료 사용" 체크'
}
if ($setOutput) {
    Write-Info '목소리가 가상 케이블로 나갑니다. OBS(오디오 입력 캡처)나 아바타 프로그램의 마이크를 "CABLE Output" 으로 고르세요.'
    Write-Info '  (내 스피커로 직접 듣고 싶으면 Windows 소리 설정 → 녹음 → CABLE Output → 속성 → 듣기 → "이 장치로 듣기")'
}
Write-Info '실행: AISTING_LIVE_실행.bat   /   EXE 만들기: AISTING_EXE_빌드.bat'
Write-Info ('설치 기록: ' + (Join-Path $Root 'aisting_install_log.txt'))
try { Stop-Transcript | Out-Null } catch {}
if ($failed -gt 0) { exit 1 }
exit 0
