"""문장 → wav 음성 변환.

- WindowsTTS: Windows 기본 음성(SAPI). 설치 없이 바로 됨. PowerShell 하나를 계속 켜 두고 재사용.
- GptSovitsTTS: GPT-SoVITS api_v2 서버(기본 127.0.0.1:9880)에 요청. 내 목소리 학습 모델용.
"""
from __future__ import annotations

import base64
import os
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from ..config import VoiceConfig

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$want = ''
if ($args[0] -ne '-') { $want = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0])) }
if ($want) { $s.SelectVoice($want) }
else {
  $ko = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1
  if ($ko) { $s.SelectVoice($ko.VoiceInfo.Name) }
}
$s.Rate = [int]$args[1]
[Console]::Out.WriteLine('READY ' + $s.Voice.Name); [Console]::Out.Flush()
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($line -eq $null -or $line -eq 'QUIT') { break }
  $parts = $line.Split('|')
  $path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[0]))
  $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[1]))
  try {
    $s.SetOutputToWaveFile($path); $s.Speak($text); $s.SetOutputToNull()
    [Console]::Out.WriteLine('OK'); [Console]::Out.Flush()
  } catch { [Console]::Out.WriteLine('ERR ' + $_.Exception.Message); [Console]::Out.Flush() }
}
"""


def _b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


class TTS:
    def synthesize(self, text: str) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        pass


class WindowsTTS(TTS):
    def __init__(self, voice: str = "", rate: int = 1):
        if os.name != "nt":
            raise RuntimeError("Windows 기본 음성은 Windows에서만 쓸 수 있습니다.")
        self._lock = threading.Lock()
        self._dir = Path(tempfile.mkdtemp(prefix="aisting_tts_"))
        script = self._dir / "tts.ps1"
        script.write_text(_PS_SCRIPT, encoding="utf-8-sig")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
             _b64(voice) if voice else "-", str(int(rate))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", creationflags=flags)
        first = self._proc.stdout.readline().strip()
        if not first.startswith("READY"):
            err = self._proc.stderr.read()[-500:] if self._proc.poll() is not None else ""
            raise RuntimeError("Windows 음성 시작 실패: " + (first or err))
        self.voice_name = first[6:]

    def synthesize(self, text: str) -> bytes:
        path = self._dir / f"{uuid.uuid4().hex}.wav"
        with self._lock:
            self._proc.stdin.write(f"{_b64(str(path))}|{_b64(text)}\n")
            self._proc.stdin.flush()
            result = self._proc.stdout.readline().strip()
        if result != "OK":
            raise RuntimeError("Windows 음성 변환 실패: " + result)
        try:
            return path.read_bytes()
        finally:
            path.unlink(missing_ok=True)

    def close(self) -> None:
        try:
            self._proc.stdin.write("QUIT\n")
            self._proc.stdin.flush()
            self._proc.wait(timeout=3)
        except Exception:
            self._proc.kill()


class GptSovitsTTS(TTS):
    def __init__(self, cfg: VoiceConfig):
        self.cfg = cfg
        self.base = cfg.gptsovits_url.rstrip("/")
        if not cfg.gptsovits_ref_audio or not cfg.gptsovits_ref_text:
            raise RuntimeError("GPT-SoVITS 참조 음성 파일과 그 문장을 설정해야 합니다.")
        if cfg.gptsovits_gpt_weights:
            self._get("/set_gpt_weights", weights_path=cfg.gptsovits_gpt_weights)
        if cfg.gptsovits_sovits_weights:
            self._get("/set_sovits_weights", weights_path=cfg.gptsovits_sovits_weights)

    def _get(self, path: str, timeout: float = 120, **params) -> bytes:
        with urlopen(self.base + path + "?" + urlencode(params), timeout=timeout) as r:
            return r.read()

    def synthesize(self, text: str) -> bytes:
        data = self._get("/tts", text=text, text_lang="ko",
                         ref_audio_path=self.cfg.gptsovits_ref_audio,
                         prompt_text=self.cfg.gptsovits_ref_text, prompt_lang="ko",
                         text_split_method="cut5", media_type="wav", streaming_mode="false")
        if not data.startswith(b"RIFF"):
            raise RuntimeError("GPT-SoVITS 응답이 wav가 아님: " + data[:200].decode("utf-8", "replace"))
        return data


class SilentTTS(TTS):
    """음성 없이 자막/로그만 (테스트용)."""

    def synthesize(self, text: str) -> bytes:
        return b""


def build_tts(cfg: VoiceConfig) -> TTS:
    if cfg.engine == "gptsovits":
        return GptSovitsTTS(cfg)
    if cfg.engine == "windows":
        return WindowsTTS(cfg.windows_voice, cfg.windows_rate)
    return SilentTTS()
