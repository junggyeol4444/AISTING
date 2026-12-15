"""내 목소리 학습 도우미 (GPT-SoVITS 사용).

순서
1) 녹음: 화면에 나오는 문장을 마이크로 읽으면 문장마다 wav로 저장 (또는 방송 녹음 파일을 넣기)
2) 학습: GPT-SoVITS 학습 화면(WebUI)을 띄우고, 데이터 폴더 경로를 알려준다
   (자르기 → 받아쓰기 → 학습 순서는 GPT-SoVITS 화면에서 버튼으로 진행)
3) 연결: 학습이 끝나면 새로 생긴 가중치 파일을 자동으로 찾아 설정에 넣고,
   녹음한 문장 하나를 참조 음성으로 지정한다.
"""
from __future__ import annotations

import shutil
import subprocess
import time
import wave
from pathlib import Path

import numpy as np

# 여러 말투가 섞이도록 고른 녹음용 문장(평서/질문/감탄/웃음/숫자)
SCRIPT = [
    "안녕하세요 여러분, 오늘도 방송에 와주셔서 감사합니다.",
    "오늘은 뭐 할까요? 채팅으로 의견 남겨주세요.",
    "아 진짜요? 그거 완전 웃기네요.",
    "잠깐만요, 이거 어떻게 하는 거였지?",
    "와 대박, 이걸 성공하네!",
    "후원 감사합니다! 진짜 힘이 나요.",
    "어제 방송 끝나고 바로 잤어요. 너무 피곤했거든요.",
    "지금 시간이 벌써 열한 시 삼십 분이네요.",
    "아니 그건 좀 아닌 것 같은데요?",
    "오케이, 그럼 이번 판만 하고 쉬었다 갈게요.",
    "여러분 저녁은 드셨어요? 저는 아직이에요.",
    "음, 그건 생각을 좀 해봐야 할 것 같아요.",
    "하하, 아 너무 웃겨서 눈물 나요.",
    "처음 오신 분들 반가워요! 편하게 채팅 쳐주세요.",
    "이번 주 토요일에는 특별 방송이 있을 예정입니다.",
    "아 망했다, 다시 해야겠네.",
    "괜찮아요, 천천히 하면 돼요.",
    "근데 진짜 궁금한 게 있는데요.",
    "그래서 결국 어떻게 됐냐면요, 아무 일도 없었어요.",
    "좋아요, 그럼 바로 시작해 볼까요?",
    "오늘 날씨가 엄청 춥더라고요. 다들 감기 조심하세요.",
    "제가 이 게임을 처음 해본 게 삼 년 전이었어요.",
    "어? 방금 뭐 지나간 것 같은데?",
    "아니 잠깐, 그 얘기 처음 듣는데요?",
    "다음 방송에서 또 만나요. 다들 잘 자요!",
    "와, 오늘 채팅 분위기 진짜 좋다.",
    "이거 하나만 더 해보고 끝낼게요, 진짜로.",
    "제 목소리 잘 들리세요? 소리 작으면 말해주세요.",
    "그건 비밀이에요. 나중에 알려드릴게요.",
    "아이고, 또 졌네. 오늘 운이 없나 봐요.",
]


def dataset_dir(data_dir: str | Path, name: str = "my_voice") -> Path:
    d = Path(data_dir) / "voice_dataset" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def record_line(path: Path, seconds: float, samplerate: int | None = None, device=None) -> float:
    """마이크로 seconds초 녹음해 wav 저장. 앞뒤 무음은 잘라낸다. 녹음 길이(초)를 돌려준다."""
    import sounddevice as sd
    if samplerate is None:   # 마이크가 지원하는 기본 샘플레이트로 (GPT-SoVITS가 알아서 변환)
        samplerate = int(sd.query_devices(device, "input")["default_samplerate"])
    audio = sd.rec(int(seconds * samplerate), samplerate=samplerate, channels=1,
                   dtype="float32", device=device)
    sd.wait()
    audio = trim_silence(audio[:, 0], pad=int(samplerate * 0.1))
    save_wav(path, audio, samplerate)
    return len(audio) / samplerate


def trim_silence(audio: np.ndarray, threshold: float = 0.02, pad: int = 3200) -> np.ndarray:
    loud = np.where(np.abs(audio) > threshold)[0]
    if len(loud) == 0:
        return audio[:0]
    return audio[max(0, loud[0] - pad): loud[-1] + pad]


def save_wav(path: Path, audio: np.ndarray, samplerate: int) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(samplerate)
        w.writeframes(pcm.tobytes())


def write_transcript(folder: Path, name: str = "my_voice") -> Path:
    """GPT-SoVITS 학습용 목록 파일(경로|화자|언어|문장)을 만든다. 녹음 문장 기준."""
    lines = []
    for i, text in enumerate(SCRIPT):
        wav = folder / f"{i:03d}.wav"
        if wav.exists() and wav.stat().st_size > 10_000:
            lines.append(f"{wav.resolve()}|{name}|ko|{text}")
    out = folder / f"{name}.list"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def add_audio_files(folder: Path, files: list[str]) -> int:
    """방송 녹음 등 긴 음성 파일을 데이터 폴더에 복사(자르기/받아쓰기는 GPT-SoVITS에서)."""
    extra = folder / "long_audio"
    extra.mkdir(exist_ok=True)
    n = 0
    for f in files:
        src = Path(f)
        if src.is_file():
            shutil.copy2(src, extra / src.name)
            n += 1
    return n


def launch_webui(gptsovits_dir: str) -> subprocess.Popen:
    root = Path(gptsovits_dir)
    for name in ("go-webui.bat", "go-webui.ps1"):
        if (root / name).exists():
            cmd = (["cmd", "/c", "start", "", str(root / name)] if name.endswith(".bat")
                   else ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(root / name)])
            return subprocess.Popen(cmd, cwd=str(root))
    raise RuntimeError("GPT-SoVITS 폴더에서 go-webui.bat 을 찾지 못했습니다. 설치 폴더를 확인하세요.")


def launch_api(gptsovits_dir: str, port: int = 9880) -> subprocess.Popen:
    """GPT-SoVITS 음성 서버(api_v2.py)를 켠다. 통합 패키지의 내장 파이썬을 우선 사용."""
    root = Path(gptsovits_dir)
    py = root / "runtime" / "python.exe"
    python = str(py) if py.exists() else "python"
    if not (root / "api_v2.py").exists():
        raise RuntimeError("GPT-SoVITS 폴더에 api_v2.py 가 없습니다.")
    return subprocess.Popen([python, "api_v2.py", "-a", "127.0.0.1", "-p", str(port)], cwd=str(root))


def newest_weights(gptsovits_dir: str) -> tuple[str, str]:
    """학습으로 새로 생긴 GPT(.ckpt), SoVITS(.pth) 가중치 중 가장 최근 것."""
    root = Path(gptsovits_dir)
    gpts = sorted(root.glob("GPT_weights*/*.ckpt"), key=lambda p: p.stat().st_mtime)
    sovs = sorted(root.glob("SoVITS_weights*/*.pth"), key=lambda p: p.stat().st_mtime)
    if not gpts or not sovs:
        raise RuntimeError("학습된 가중치 파일을 찾지 못했습니다. GPT-SoVITS에서 학습을 끝냈는지 확인하세요.")
    return str(gpts[-1].resolve()), str(sovs[-1].resolve())


def pick_reference(folder: Path) -> tuple[str, str]:
    """참조 음성: 3~10초 길이인 녹음 중 가장 긴 것과 그 문장."""
    best = None
    for i, text in enumerate(SCRIPT):
        wav = folder / f"{i:03d}.wav"
        if not wav.exists():
            continue
        with wave.open(str(wav)) as w:
            sec = w.getnframes() / w.getframerate()
        if 3.0 <= sec <= 10.0 and (best is None or sec > best[0]):
            best = (sec, str(wav.resolve()), text)
    if best is None:
        raise RuntimeError("참조로 쓸 3~10초짜리 녹음이 없습니다. 문장을 조금 더 녹음해 주세요.")
    return best[1], best[2]


def wait_for_api(url: str, timeout: float = 120) -> bool:
    from urllib.request import urlopen
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urlopen(url.rstrip("/") + "/docs", timeout=3).read(10)
            return True
        except Exception:
            time.sleep(2)
    return False
