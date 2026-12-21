# -*- mode: python ; coding: utf-8 -*-
# AISTING 새 방송 엔진 EXE 빌드 설정 (PyInstaller)
# 직접 실행할 필요 없음: AISTING_EXE_빌드.bat 이 이 파일로 빌드한다.
# 결과: dist\AISTING_LIVE\AISTING_LIVE.exe  (폴더째로 옮겨서 쓰는 방식 — 시작이 빠르고 백신 오탐이 적음)
import os
import sys

ROOT = os.path.abspath(SPECPATH)  # noqa: F821  (PyInstaller가 넣어 주는 값)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)

# 함수 안에서 늦게 불러오는 모듈까지 빠짐없이 넣기
hidden = []
try:
    from PyInstaller.utils.hooks import collect_submodules
    hidden = collect_submodules("aisting_live")
except Exception:
    pass
hidden += [
    "aisting_live.sources.chzzk", "aisting_live.sources.soop", "aisting_live.sources.twitch",
    "aisting_live.sources.youtube", "aisting_live.voice.tts", "aisting_live.voice.player",
    "aisting_live.voice.speaker", "aisting_live.voice.speakable", "aisting_live.voice.training",
    "aisting_live.gui", "aisting_live.selftest",
    "sounddevice", "_sounddevice_data", "obsws_python", "websocket", "numpy", "tkinter",
]

a = Analysis(
    [os.path.join(ROOT, "scripts", "aisting_live_app.py")],
    pathex=[SRC],
    binaries=[],
    datas=[],
    hiddenimports=sorted(set(hidden)),
    hookspath=[],
    runtime_hooks=[],
    # 예전 프로그램 코드와 쓰지 않는 큰 라이브러리는 빼서 크기를 줄인다
    excludes=["ai_broadcaster", "matplotlib", "pandas", "scipy", "PIL", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AISTING_LIVE",
    debug=False,
    strip=False,
    upx=False,
    console=False,          # 검은 명령창 없이 실행 화면만
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AISTING_LIVE",
)
