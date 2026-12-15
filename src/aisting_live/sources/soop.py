"""SOOP(구 아프리카TV) 채팅 수신 (로그인 없이 읽기 전용).

패킷: ESC TAB + 4자리 명령 + 6자리 길이 + 2자리 옵션 + FF로 나뉜 필드
일반 채팅 0005 / 별풍선 0018
※ 별풍선(0018) 필드 위치는 공개 자료 기준이며 실제 방송으로는 아직 확인 안 됨.
"""
from __future__ import annotations

import re
import ssl
import time
from urllib.parse import urlencode

from ..chat import ChatMessage
from .base import ChatSource, NotLiveYet, http_json

ESC = "\x1b\t"
FF = "\x0c"


def _packet(code: str, body_fields: list[str]) -> str:
    body = (FF + FF.join(body_fields) + FF) if body_fields else FF
    return f"{ESC}{code}{len(body.encode('utf-8')):06d}00{body}"


def parse_packets(raw) -> list[ChatMessage]:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    if not isinstance(raw, str) or ESC not in raw:
        return []
    out = []
    for frame in raw.split(ESC)[1:]:
        code = frame[:4]
        fields = frame[12:].split(FF)
        if code == "0005" and len(fields) >= 3:
            text, uid = fields[1], fields[2]
            nick = (fields[6] if len(fields) > 6 and fields[6] not in ("", "0", "-1")
                    else fields[3] if len(fields) > 3 and fields[3] else uid)
            uid = uid.split("(")[0]
            if text:
                out.append(ChatMessage("soop", nick, text, user_id=uid))
        elif code == "0018" and len(fields) >= 5:
            # 별풍선: 받은 방송자ID, 보낸사람ID, 보낸사람닉, 개수 ... 순서로 알려져 있음
            uid, nick = fields[2], fields[3]
            count = 0
            for f in fields[4:8]:
                if f.isdigit():
                    count = int(f)
                    break
            if count > 0:
                out.append(ChatMessage("soop", nick or uid, "", donation=count,
                                       donation_label=f"별풍선 {count}개",
                                       user_id=uid.split("(")[0]))
    return out


class SoopSource(ChatSource):
    platform = "soop"

    def __init__(self, bj_id: str, on_message, on_status=None):
        super().__init__(on_message, on_status)
        bj_id = bj_id.strip()
        self.bno = ""
        if "/" in bj_id:              # "아이디/방송번호" 형태도 허용
            bj_id, self.bno = bj_id.split("/", 1)
        if not re.fullmatch(r"[A-Za-z0-9_]{2,30}", bj_id):
            raise ValueError("SOOP 방송자 ID가 올바르지 않습니다.")
        self.bj_id = bj_id
        self._sock = None

    def _channel_info(self) -> dict:
        form = urlencode({"bid": self.bj_id, "bno": self.bno, "type": "live",
                          "confirm_adult": "false", "player_type": "html5",
                          "mode": "landing", "from_api": "0", "pwd": "",
                          "stream_type": "common", "quality": "HD"}).encode()
        data = http_json("https://live.sooplive.com/afreeca/player_live_api.php?"
                         + urlencode({"bjid": self.bj_id}), data=form,
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        channel = data.get("CHANNEL") or {}
        if str(channel.get("RESULT")) != "1" or not channel.get("CHATNO"):
            raise NotLiveYet("SOOP 방송 꺼짐")
        return channel

    def connect_and_read(self) -> None:
        import websocket
        ch = self._channel_info()
        domain, chatno, port = ch.get("CHDOMAIN"), str(ch.get("CHATNO")), ch.get("CHPT")
        if not domain or not str(port).isdigit():
            raise RuntimeError("SOOP 채팅 서버 정보 없음")
        sock = websocket.create_connection(
            f"wss://{domain}:{int(port) + 1}/Websocket/{self.bj_id}",
            timeout=10, subprotocols=["chat"],
            sslopt={"cert_reqs": ssl.CERT_REQUIRED, "check_hostname": True})
        self._sock = sock
        sock.send(_packet("0001", ["", "", "16"]))
        sock.settimeout(1.0)
        joined = False
        last_ping = time.monotonic()
        while not self.stopped:
            if joined and time.monotonic() - last_ping > 60:
                sock.send(_packet("0000", []))
                last_ping = time.monotonic()
            try:
                raw = sock.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not raw:
                raise RuntimeError("SOOP 서버가 연결을 닫음")
            text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
            for frame in text.split(ESC)[1:]:
                code = frame[:4]
                if code == "0001" and not joined:
                    sock.send(_packet("0002", [chatno, "", "", "", ""]))
                elif code == "0002":
                    joined = True
                    self.connected = True
                    self.status("연결됨")
                elif code == "0007":
                    raise RuntimeError("SOOP 서버가 퇴장 처리함")
            if joined:
                for msg in parse_packets(text):
                    self.emit(msg)

    def _close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
