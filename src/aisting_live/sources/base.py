"""채팅 수신기 공통 부분: 별도 스레드에서 돌고, 끊기면 자동 재접속."""
from __future__ import annotations

import json
import threading
import time
import traceback
from typing import Callable
from urllib.request import Request, urlopen

from ..chat import ChatMessage

OnMessage = Callable[[ChatMessage], None]
OnStatus = Callable[[str, str], None]   # (플랫폼, 상태 문구)

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def http_json(url: str, *, data: bytes | None = None, headers: dict | None = None,
              timeout: float = 10) -> dict:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        h.update(headers)
    with urlopen(Request(url, data=data, headers=h), timeout=timeout) as r:
        return json.loads(r.read(2_000_000).decode("utf-8"))


class NotLiveYet(RuntimeError):
    """방송이 아직 켜지지 않아 채팅방이 없음(조금 뒤 다시 시도)."""

    def __init__(self, text: str, retry_seconds: float = 15.0):
        super().__init__(text)
        self.retry_seconds = retry_seconds


class ChatSource(threading.Thread):
    platform = "base"

    def __init__(self, on_message: OnMessage, on_status: OnStatus | None = None):
        super().__init__(daemon=True, name=f"chat-{self.platform}")
        self.on_message = on_message
        self.on_status = on_status or (lambda p, s: None)
        self._stop_event = threading.Event()
        self.connected = False

    def stop(self) -> None:
        self._stop_event.set()
        self._close()

    @property
    def stopped(self) -> bool:
        return self._stop_event.is_set()

    def status(self, text: str) -> None:
        try:
            self.on_status(self.platform, text)
        except Exception:
            pass

    def emit(self, msg: ChatMessage) -> None:
        try:
            self.on_message(msg)
        except Exception:
            traceback.print_exc()

    def run(self) -> None:
        delay = 3.0
        while not self.stopped:
            try:
                self.status("연결 중")
                self.connect_and_read()
                delay = 3.0
            except NotLiveYet as e:
                self.status(f"방송 대기 중 ({e})")
                delay = e.retry_seconds
            except Exception as e:  # 네트워크 오류 등: 잠시 뒤 재접속
                if self.stopped:
                    break
                self.status(f"연결 끊김: {type(e).__name__}: {e}")
                delay = min(delay * 1.5, 60.0)
            finally:
                self.connected = False
                self._close()
            if self._stop_event.wait(delay):
                break
        self.status("중지됨")

    # 하위 클래스가 구현
    def connect_and_read(self) -> None:
        raise NotImplementedError

    def _close(self) -> None:
        pass
