"""wav 재생: 원하는 출력 장치(예: VB-CABLE의 "CABLE Input")로 보낸다.

OBS·VTube Studio가 그 가상 케이블을 마이크로 받으면 방송에 목소리가 나가고 입도 움직인다.
"""
from __future__ import annotations

import io
import threading
import wave

import numpy as np


def list_output_devices() -> list[str]:
    import sounddevice as sd
    names = []
    for d in sd.query_devices():
        if d.get("max_output_channels", 0) > 0 and d["name"] not in names:
            names.append(d["name"])
    return names


def _find_device(name: str):
    if not name:
        return None
    import sounddevice as sd
    low = name.lower()
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_output_channels", 0) > 0 and low in d["name"].lower():
            return i
    raise RuntimeError(f"출력 장치 '{name}'을(를) 찾지 못했습니다. 장치 목록을 확인하세요.")


def decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width == 2:
        audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        audio = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        audio = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    else:
        raise RuntimeError("지원하지 않는 wav 형식")
    return audio.reshape(-1, ch), rate


def resample(audio: np.ndarray, rate: int, new_rate: int) -> np.ndarray:
    if rate == new_rate or len(audio) == 0:
        return audio
    n = int(round(len(audio) * new_rate / rate))
    x_old = np.linspace(0, 1, len(audio), endpoint=False)
    x_new = np.linspace(0, 1, n, endpoint=False)
    return np.stack([np.interp(x_new, x_old, audio[:, c]) for c in range(audio.shape[1])],
                    axis=1).astype(np.float32)


class Player:
    def __init__(self, device: str = "", volume: float = 1.0):
        self.device = _find_device(device)
        self.volume = volume
        self._stop = threading.Event()

    def play(self, wav_bytes: bytes) -> None:
        """끝까지 재생(중간에 stop()하면 멈춤)."""
        if not wav_bytes:
            return
        import sounddevice as sd
        audio, rate = decode_wav(wav_bytes)
        audio = np.clip(audio * self.volume, -1, 1).astype(np.float32)
        try:
            self._play(audio, rate)
        except sd.PortAudioError:
            # 장치가 이 샘플레이트를 지원하지 않음 → 장치 기본 샘플레이트로 바꿔서 다시
            dev = sd.query_devices(self.device, "output")
            new_rate = int(dev["default_samplerate"])
            if new_rate == rate:
                raise
            self._play(resample(audio, rate, new_rate), new_rate)

    def _play(self, audio: np.ndarray, rate: int) -> None:
        import sounddevice as sd
        self._stop.clear()
        done = threading.Event()
        pos = 0

        def callback(out, frames, _time, _status):
            nonlocal pos
            chunk = audio[pos:pos + frames]
            out[:len(chunk)] = chunk
            out[len(chunk):] = 0
            pos += frames
            if pos >= len(audio) or self._stop.is_set():
                raise sd.CallbackStop

        with sd.OutputStream(samplerate=rate, channels=audio.shape[1], device=self.device,
                             dtype="float32", callback=callback, finished_callback=done.set):
            done.wait(timeout=len(audio) / rate + 5)

    def stop(self) -> None:
        self._stop.set()
