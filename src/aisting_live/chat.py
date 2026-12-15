"""방송 채팅 한 건을 나타내는 공통 형식."""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class ChatMessage:
    platform: str          # chzzk / soop / youtube / twitch / test
    user: str              # 닉네임
    text: str              # 채팅 본문
    donation: int = 0      # 후원 금액(원 환산이 아닌 플랫폼 원래 단위). 0이면 일반 채팅
    donation_label: str = ""  # 예: "치즈 1000", "별풍선 10개", "Super Chat ₩5,000"
    user_id: str = ""      # 플랫폼 내부 ID (없으면 닉네임)
    received_at: float = field(default_factory=time.monotonic)

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.user_id or self.user}"

    @property
    def is_donation(self) -> bool:
        return self.donation > 0

    def describe(self) -> str:
        if self.is_donation:
            label = self.donation_label or f"후원 {self.donation}"
            body = self.text or "(메시지 없음)"
            return f"[{label}] {self.user}: {body}"
        return f"{self.user}: {self.text}"
