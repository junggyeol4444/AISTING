"""방송 채팅 한 건을 나타내는 공통 형식."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

EMOTE_ONLY = "(이모티콘)"
_CHZZK_EMOTE = re.compile(r"\{:[^{}:\s]{1,60}:\}")      # 치지직 이모티콘 코드 {:d_60:} (실제 방송에서 확인)
_URL = re.compile(r"(https?://|www\.)\S+", re.I)


def clean_chat_text(text: str, max_len: int = 120) -> str:
    """AI에게 넘기기 전에 채팅을 사람이 보는 모양으로 정리한다.
    - 이모티콘 코드는 지운다. 이모티콘만 친 채팅은 '(이모티콘)'
    - 링크는 '(링크)'로 (주소를 읽지 않는다)
    - 너무 긴 채팅은 앞부분만"""
    original = text or ""
    t = _CHZZK_EMOTE.sub(" ", original)
    t = _URL.sub("(링크)", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t and original.strip():
        return EMOTE_ONLY
    if len(t) > max_len:
        t = t[:max_len].rstrip() + "…"
    return t


@dataclass
class ChatMessage:
    platform: str          # chzzk / soop / youtube / twitch / test
    user: str              # 닉네임
    text: str              # 채팅 본문
    donation: int = 0      # 후원 금액(원 환산이 아닌 플랫폼 원래 단위). 0이면 일반 채팅
    donation_label: str = ""  # 예: "치즈 1000", "별풍선 10개", "Super Chat ₩5,000"
    user_id: str = ""      # 플랫폼 내부 ID (없으면 닉네임)
    received_at: float = field(default_factory=time.monotonic)
    kind: str = "chat"     # chat / donation / subscription (금액이 0인 후원·구독도 후원처럼 먼저 읽음)

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.user_id or self.user}"

    @property
    def is_donation(self) -> bool:
        return self.donation > 0 or self.kind in ("donation", "subscription")

    def describe(self) -> str:
        if self.is_donation:
            label = self.donation_label or (f"후원 {self.donation}" if self.donation else "후원")
            body = self.text or "(메시지 없음)"
            return f"[{label}] {self.user}: {body}"
        return f"{self.user}: {self.text}"
