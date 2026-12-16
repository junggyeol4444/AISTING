"""치지직 채팅 수신 (로그인 없이 읽기 전용).

일반 채팅: cmd 93101 (msgTypeCode 1) / 최근 채팅 묶음: 15101 (연결 전 채팅이라 안 읽음)
cmd 93102 에는 여러 종류가 섞여 온다 (2026-12-16 실제 방송 6개 채널에서 확인):
  msgTypeCode 10 = 후원 (extras: payAmount 금액(0인 경우도 있음), isAnonymous, donationType CHAT/MISSION_*,
                         익명이면 profile 없음, 아니면 extras.nickname)
  msgTypeCode 11 = 구독 (extras: month, tierName, nickname)
  msgTypeCode 30 = 시스템 안내 ("채팅 참여가 제한되었습니다." 등) → 시청자 채팅 아님, 무시
이모티콘은 본문에 {:이름:} 코드로 들어온다 (chat.clean_chat_text 에서 정리).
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


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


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
        code = item.get("msgTypeCode", item.get("messageTypeCode"))
        text = item.get("msg") if isinstance(item.get("msg"), str) else item.get("content", "")
        if not isinstance(text, str):
            text = ""
        profile = _json_or_dict(item.get("profile"))
        extras = _json_or_dict(item.get("extras"))
        nick = profile.get("nickname") or extras.get("nickname") or ""
        uid = str(item.get("uid") or profile.get("userIdHash") or "")
        if cmd == CMD_CHAT:
            if code not in (None, 1) or not text or not nick:
                continue          # 일반 채팅만. 시스템 안내 등은 무시
            out.append(ChatMessage("chzzk", str(nick), text, user_id=uid))
        elif code == 10:          # 후원
            amount = _int(extras.get("payAmount"))
            if extras.get("isAnonymous"):
                nick, uid = "익명 후원자", ""
            kind_name = "미션 후원" if str(extras.get("donationType") or "").startswith("MISSION") else "후원"
            label = f"{kind_name} 치즈 {amount}" if amount > 0 else kind_name
            body_text = text or str(extras.get("missionText") or "")
            out.append(ChatMessage("chzzk", str(nick or "후원자"), body_text, donation=amount,
                                   donation_label=label, user_id=uid, kind="donation"))
        elif code == 11:          # 구독
            month = _int(extras.get("month"))
            label = f"구독 {month}개월" if month else "구독"
            body_text = "" if text.strip().isdigit() else text
            out.append(ChatMessage("chzzk", str(nick or "구독자"), body_text, donation_label=label,
                                   user_id=uid, kind="subscription"))
        # 그 밖의 종류(30 시스템 안내 등)는 시청자 채팅이 아니므로 무시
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
