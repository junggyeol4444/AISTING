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

# 주의: 창 없이(CREATE_NO_WINDOW) 띄우므로 콘솔이 없다. [Console]::OutputEncoding 같은 콘솔 설정을 하면
# 오류로 멈춘다(실제 Windows 에서 확인). 그래서 주고받는 글은 전부 base64(영문자)로만 보낸다.
_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
function Send([string]$kind, [string]$text) {
  $b = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($text))
  [Console]::Out.WriteLine($kind + ' ' + $b); [Console]::Out.Flush()
}
try {
  Add-Type -AssemblyName System.Speech
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $want = ''
  if ($args[0] -ne '_') { $want = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($args[0])) }
  if ($want) { $s.SelectVoice($want) }
  else {
    $ko = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1
    if ($ko) { $s.SelectVoice($ko.VoiceInfo.Name) }
  }
  $s.Rate = [int]($args[1].Substring(1))
} catch { Send 'FAIL' $_.Exception.Message; exit 1 }
Send 'READY' ($s.Voice.Name + '|' + $s.Voice.Culture.Name)
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($line -eq $null -or $line -eq 'QUIT') { break }
  try {
    $parts = $line.Split('|')
    $path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[0]))
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[1]))
    $s.SetOutputToWaveFile($path); $s.Speak($text); $s.SetOutputToNull()
    Send 'OK' ''
  } catch {
    try { $s.SetOutputToNull() } catch {}
    Send 'ERR' $_.Exception.Message
  }
}
"""


def _wav_frames(data: bytes) -> int:
    import io
    import wave
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes()
    except Exception:
        return 0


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
             # '-'로 시작하는 값은 PowerShell 이 매개변수 이름으로 읽으므로(실제 Windows 에서 확인)
             # 빈 음성 이름은 '_', 말 빠르기는 'r' 을 붙여서 넘긴다 (예: r-2)
             _b64(voice) if voice else "_", f"r{int(rate)}"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=flags)
        kind, text = self._read_msg()
        if kind != "READY":
            detail = text
            if not detail:   # 스크립트가 아예 못 돌았으면 PowerShell 이 남긴 오류를 기다렸다 읽는다
                try:
                    self._proc.wait(timeout=5)
                    detail = (self._proc.stderr.read() or "").strip()[-500:]
                except Exception:
                    detail = ""
            self._kill()
            raise RuntimeError("Windows 음성 시작 실패: " + (detail or kind or "알 수 없는 오류"))
        self.voice_name, _, self.voice_culture = text.partition("|")
        # 한국어 음성이 아니면 한국어 문장이 소리 없이(빈 wav) 만들어진다 (실제 Windows 에서 확인)
        self.korean = self.voice_culture.lower().startswith("ko")

    def korean_problem(self) -> str:
        """한국어로 말할 수 없으면 이유 문구, 괜찮으면 빈 문자열."""
        if self.korean:
            return ""
        return (f"지금 Windows 음성({self.voice_name})은 한국어를 읽지 못해 소리가 나지 않습니다. "
                "Windows 에 한국어 음성(Microsoft Heami)이 있어야 합니다. 설정의 'Windows 음성 이름'을 비우면 "
                "한국어 음성을 자동으로 고르고, 없으면 목소리 종류를 gptsovits 로 바꾸세요.")

    def _read_msg(self) -> tuple[str, str]:
        line = (self._proc.stdout.readline() or "").strip()
        kind, _, payload = line.partition(" ")
        try:
            text = base64.b64decode(payload).decode("utf-8", "replace") if payload else ""
        except Exception:
            text = payload
        return kind, text

    def _kill(self) -> None:
        try:
            self._proc.kill()
        except Exception:
            pass

    def synthesize(self, text: str) -> bytes:
        path = self._dir / f"{uuid.uuid4().hex}.wav"
        with self._lock:
            self._proc.stdin.write(f"{_b64(str(path))}|{_b64(text)}\n")
            self._proc.stdin.flush()
            kind, text = self._read_msg()
        if kind != "OK":
            raise RuntimeError("Windows 음성 변환 실패: " + (text or kind or "응답 없음"))
        try:
            data = path.read_bytes()
        finally:
            path.unlink(missing_ok=True)
        if _wav_frames(data) == 0:
            return b""   # 소리 없는 wav 는 재생하지 않는다(자막만 읽는 시간만큼 보여줌)
        return data

    def close(self) -> None:
        try:
            self._proc.stdin.write("QUIT\n")
            self._proc.stdin.flush()
            self._proc.wait(timeout=3)
        except Exception:
            self._kill()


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
                         text_split_method="cut5", media_type="wav")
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
