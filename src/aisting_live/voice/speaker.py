"""문장 흐름을 받아 '다음 문장 생각하기/음성 만들기'와 '지금 문장 재생'을 동시에 한다.

AI가 첫 문장을 내놓는 순간 음성 변환을 시작하고, 변환이 끝나면 바로 재생한다.
그동안 AI는 다음 문장을 계속 만든다.
"""
from __future__ import annotations

import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable

from .player import Player
from .speakable import speakable
from .tts import TTS

_END = object()


class Speaker:
    def __init__(self, tts: TTS, player: Player | None,
                 on_line: Callable[[str], None] | None = None,
                 on_idle: Callable[[], None] | None = None):
        self.tts = tts
        self.player = player
        self.on_line = on_line or (lambda s: None)
        self.on_idle = on_idle or (lambda: None)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
        self.cancel = threading.Event()
        self.speaking = False
        self.errors: list[str] = []
        self.first_audio_delay: float | None = None   # 말하기 요청 → 첫 소리까지(초)

    def say(self, lines: Iterable[str]) -> list[str]:
        """문장들을 차례로 말하고, 실제로 말한 문장 목록을 돌려준다."""
        self.cancel.clear()
        self.speaking = True
        self.first_audio_delay = None
        started = time.monotonic()
        jobs: queue.Queue = queue.Queue()
        said: list[str] = []

        def play_loop():
            while True:
                item = jobs.get()
                if item is _END:
                    return
                line, future = item
                try:
                    wav = future.result(timeout=120)
                except Exception as e:
                    self.errors.append(f"음성 변환 실패: {e}")
                    wav = b""
                if self.cancel.is_set():
                    continue
                if self.first_audio_delay is None:
                    self.first_audio_delay = time.monotonic() - started
                self.on_line(line)
                said.append(line)
                if self.player is not None and wav:
                    try:
                        self.player.play(wav)
                    except Exception as e:
                        self.errors.append(f"재생 실패: {e}")
                elif not wav:
                    self.cancel.wait(min(4.0, 0.12 * len(line)))  # 음성 없으면 읽는 시간만큼

        player_thread = threading.Thread(target=play_loop, daemon=True)
        player_thread.start()
        try:
            for line in lines:
                if self.cancel.is_set():
                    break
                jobs.put((line, self._pool.submit(self._synth, line)))
        except Exception as e:
            self.errors.append(f"대사 생성 실패: {type(e).__name__}: {e}")
        finally:
            jobs.put(_END)
            player_thread.join()
            self.speaking = False
            self.on_idle()
        return said

    def _synth(self, line: str) -> bytes:
        """자막은 원래 글, 목소리는 소리 내는 말로 (ㅋㅋ → 크크 등)."""
        spoken = speakable(line)
        return self.tts.synthesize(spoken) if spoken else b""

    def stop(self) -> None:
        self.cancel.set()
        if self.player is not None:
            self.player.stop()

    def close(self) -> None:
        self.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.tts.close()
