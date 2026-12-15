"""트위치 채팅 수신 (익명 읽기 전용 IRC over WebSocket)."""
from __future__ import annotations

import random
import re

from ..chat import ChatMessage
from .base import ChatSource


def _unescape(v: str) -> str:
    return (v.replace("\\s", " ").replace("\\:", ";").replace("\\\\", "\\")
            .replace("\\r", "").replace("\\n", ""))


def parse_line(line: str) -> ChatMessage | None:
    tags = {}
    if line.startswith("@"):
        raw_tags, _, line = line[1:].partition(" ")
        for kv in raw_tags.split(";"):
            k, _, v = kv.partition("=")
            tags[k] = _unescape(v)
    m = re.match(r":(\w+)!\S+ PRIVMSG #\S+ :(.*)", line)
    if not m:
        return None
    login, text = m.group(1), m.group(2)
    if text.startswith("\x01ACTION ") and text.endswith("\x01"):
        text = text[8:-1]
    bits = int(tags.get("bits") or 0) if (tags.get("bits") or "").isdigit() else 0
    return ChatMessage("twitch", tags.get("display-name") or login, text,
                       donation=bits, donation_label=f"비트 {bits}" if bits else "",
                       user_id=tags.get("user-id") or login)


class TwitchSource(ChatSource):
    platform = "twitch"

    def __init__(self, channel: str, on_message, on_status=None):
        super().__init__(on_message, on_status)
        channel = channel.strip().lstrip("#").lower()
        if not re.fullmatch(r"[a-z0-9_]{3,25}", channel):
            raise ValueError("트위치 채널 이름은 영문/숫자/밑줄 3~25자입니다.")
        self.channel = channel
        self._sock = None

    def connect_and_read(self) -> None:
        import websocket
        sock = websocket.create_connection("wss://irc-ws.chat.twitch.tv:443", timeout=10)
        self._sock = sock
        sock.send("CAP REQ :twitch.tv/tags twitch.tv/commands")
        sock.send("PASS SCHMOOZE")
        sock.send(f"NICK justinfan{random.randint(10000, 99999)}")
        sock.send(f"JOIN #{self.channel}")
        sock.settimeout(1.0)
        while not self.stopped:
            try:
                raw = sock.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not raw:
                raise RuntimeError("트위치 서버가 연결을 닫음")
            for line in raw.split("\r\n"):
                if not line:
                    continue
                if line.startswith("PING"):
                    sock.send("PONG" + line[4:])
                elif " RECONNECT" in line:
                    raise RuntimeError("트위치 서버 재접속 요청")
                elif " 366 " in line or " JOIN #" in line:
                    if not self.connected:
                        self.connected = True
                        self.status("연결됨")
                else:
                    msg = parse_line(line)
                    if msg:
                        self.emit(msg)

    def _close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
