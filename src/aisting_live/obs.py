"""OBS 제어 (OBS 28 이상 내장 WebSocket v5). 방송 시작/종료, 자막 텍스트 소스 변경."""
from __future__ import annotations

import time

from .config import ObsConfig


class Obs:
    def __init__(self, cfg: ObsConfig):
        self.cfg = cfg
        self._client = None

    def _c(self):
        if self._client is None:
            import obsws_python as obs
            self._client = obs.ReqClient(host=self.cfg.host, port=self.cfg.port,
                                         password=self.cfg.password or "", timeout=5)
        return self._client

    def is_streaming(self) -> bool:
        return bool(self._c().get_stream_status().output_active)

    def start_stream(self, wait_seconds: float = 20) -> None:
        if self.is_streaming():
            return
        self._c().start_stream()
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self.is_streaming():
                return
            time.sleep(1)
        raise RuntimeError("OBS 방송 시작 신호를 보냈지만 방송이 켜지지 않았습니다.")

    def stop_stream(self) -> None:
        if self.is_streaming():
            self._c().stop_stream()

    def set_subtitle(self, text: str) -> None:
        if not self.cfg.subtitle_source:
            return
        try:
            self._c().set_input_settings(self.cfg.subtitle_source, {"text": text}, True)
        except Exception:
            pass   # 자막 실패는 방송을 멈추지 않는다

    def set_scene(self, name: str) -> None:
        if not name:
            return
        try:
            self._c().set_current_program_scene(name)
        except Exception:
            pass   # 장면 전환 실패는 방송을 멈추지 않는다

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
