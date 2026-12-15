"""치지직 채팅 수신 (로그인 없이 읽기 전용).

일반 채팅: cmd 93101 / 최근 채팅 묶음: 15101 / 후원: 93102
※ 후원 프레임 형식(extras 안 payAmount)은 공개 라이브러리 기준이며 실제 방송으로는 아직 확인 안 됨.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlencode

from ..chat import ChatMessage
from .base import ChatSource, NotLiveYet, http_json

CMD_PING, CMD_PONG, CMD_CONNECT, CMD_CONNECTED = 0, 10000, 100, 10100
CMD_CHAT, CMD_DONATION, CMD_RECENT = 93101, 93102, 15101


def _json_or_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            out = json.loads(value)
            return out if isinstance(out, dict) else {}
        except ValueError:
            return {}
    return {}


def parse_frame(raw: str) -> list[ChatMessage]:
    frame = json.loads(raw)
    if not isinstance(frame, dict):
        return []
    cmd = frame.get("cmd")
    if cmd not in (CMD_CHAT, CMD_DONATION):
        return []   # 최근 채팅(15101)은 연결 전 지나간 채팅이라 읽지 않음
    body = frame.get("bdy")
    if isinstance(body, dict):
        body = body.get("messageList")
    if not isinstance(body, list):
        return []
    out = []
    for item in body:
        if not isinstance(item, dict):
            continue
        text = item.get("msg") if isinstance(item.get("msg"), str) else item.get("content", "")
        if not isinstance(text, str):
            text = ""
        profile = _json_or_dict(item.get("profile"))
        extras = _json_or_dict(item.get("extras"))
        nick = profile.get("nickname") or "익명"
        uid = str(item.get("uid") or profile.get("userIdHash") or "")
        amount = 0
        if cmd == CMD_DONATION or item.get("msgTypeCode") == 10 or "payAmount" in extras:
            try:
                amount = int(extras.get("payAmount") or 0)
            except (TypeError, ValueError):
                amount = 0
            if extras.get("isAnonymous"):
                nick = "익명 후원자"
        if not text and amount <= 0:
            continue
        out.append(ChatMessage("chzzk", str(nick), text, donation=amount,
                               donation_label=f"치즈 {amount}" if amount else "",
                               user_id=uid))
    return out


class ChzzkSource(ChatSource):
    platform = "chzzk"

    def __init__(self, channel_id: str, on_message, on_status=None):
        super().__init__(on_message, on_status)
        channel_id = channel_id.strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", channel_id):
            raise ValueError("치지직 채널 ID는 32자리 영문/숫자입니다 (채널 주소 맨 끝 부분).")
        self.channel_id = channel_id
        self._sock = None

    def connect_and_read(self) -> None:
        import websocket
        live = http_json("https://api.chzzk.naver.com/polling/v2/channels/"
                         f"{self.channel_id}/live-status")
        content = live.get("content") or {}
        chat_id = content.get("chatChannelId")
        if not chat_id:
            raise NotLiveYet("치지직 방송 꺼짐")
        token = http_json("https://comm-api.game.naver.com/nng_main/v1/chats/access-token?"
                          + urlencode({"channelId": chat_id, "chatType": "STREAMING"}))
        access = (token.get("content") or {}).get("accessToken")
        if not access:
            raise RuntimeError("치지직 채팅 토큰을 받지 못함")
        server = sum(map(ord, chat_id)) % 9 + 1
        sock = websocket.create_connection(f"wss://kr-ss{server}.chat.naver.com/chat", timeout=10)
        self._sock = sock
        sock.send(json.dumps({"ver": "2", "cmd": CMD_CONNECT, "tid": 1, "cid": chat_id,
                              "svcid": "game", "bdy": {"uid": None, "devType": 2001,
                                                       "accTkn": access, "auth": "READ"}}))
        sock.settimeout(1.0)
        last_ping = time.monotonic()
        while not self.stopped:
            if time.monotonic() - last_ping > 20:
                sock.send(json.dumps({"ver": "2", "cmd": CMD_PING}))
                last_ping = time.monotonic()
            try:
                raw = sock.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not raw:
                raise RuntimeError("치지직 서버가 연결을 닫음")
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            cmd = data.get("cmd") if isinstance(data, dict) else None
            if cmd == CMD_PING:
                sock.send(json.dumps({"ver": "2", "cmd": CMD_PONG}))
                continue
            if cmd == CMD_CONNECTED:
                self.connected = True
                self.status("연결됨")
                continue
            for msg in parse_frame(raw):
                self.emit(msg)

    def _close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
