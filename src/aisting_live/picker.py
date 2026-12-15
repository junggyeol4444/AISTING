"""사람 스트리머처럼 채팅을 고르는 선택기.

- 채팅이 적을 때: 전부 읽는다(오래된 것부터). 같은 사람이 연달아 친 채팅은 한 번에.
- 채팅이 많을 때: 지금 화면에 보이는 최근 채팅 중에서 고른다. 지나간 채팅은 넘긴다.
- 후원 채팅은 절대 버리지 않고 먼저 읽는다.
- 질문, 방송인 이름을 부른 채팅, 자주 오는 시청자 채팅을 먼저 집는다.
- 같은 반응(ㅋㅋ 등)이 몰리면 하나하나 답하지 않고 분위기로만 넘긴다.
- 금지어가 들어간 채팅(악플)은 무시한다.
"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field

from .chat import ChatMessage

_LAUGH = re.compile(r"^[ㅋㅎㄱㄲzZ~!?.\s]+$")
_SHORT_REACTION = re.compile(r"^[ㅠㅜㄷㄷㅇㅇㄴㄴ?!~.\s]+$")
_QUESTION_HINTS = ("?", "뭐", "왜", "어떻게", "언제", "어디", "누구", "몇", "할까", "해요", "했어",
                   "하나요", "인가요", "나요", "가요", "니?", "냐")


@dataclass
class PickerSettings:
    streamer_names: tuple[str, ...] = ("아이스팅",)
    busy_threshold: int = 6          # 대기 채팅이 이보다 많으면 '많을 때' 방식
    visible_window: int = 15         # 많을 때 화면에 보인다고 보는 최근 채팅 수
    stale_seconds: float = 25.0      # 많을 때 이보다 오래된 일반 채팅은 넘김
    max_buffer: int = 500            # 메모리 보호용 일반 채팅 최대 보관 수
    banned_words: tuple[str, ...] = ()


@dataclass
class Turn:
    """AI가 이번에 반응할 내용."""
    focus: list[ChatMessage]                 # 이번에 직접 반응할 채팅(같은 사람 것은 묶음)
    visible: list[ChatMessage] = field(default_factory=list)  # 화면에 보이는 주변 채팅(분위기 참고용)
    mood: str = ""                           # 예: "ㅋㅋ 반응이 많음"
    skipped: int = 0                         # 이번에 넘긴 채팅 수


class ChatPicker:
    def __init__(self, settings: PickerSettings | None = None):
        self.settings = settings or PickerSettings()
        self._lock = threading.Lock()
        self._normal: deque[ChatMessage] = deque()
        self._donations: deque[ChatMessage] = deque()
        self._seen_users: Counter[str] = Counter()
        self.total_received = 0
        self.total_skipped = 0

    # ---- 입력 ----
    def add(self, msg: ChatMessage) -> None:
        text = (msg.text or "").strip()
        with self._lock:
            self.total_received += 1
            self._seen_users[msg.key] += 1
            if msg.is_donation:
                self._donations.append(msg)   # 후원은 금지어 검사 없이 보존(내용은 AI가 판단)
                return
            if not text or self._is_banned(text):
                self.total_skipped += 1
                return
            self._normal.append(msg)
            while len(self._normal) > self.settings.max_buffer:
                self._normal.popleft()
                self.total_skipped += 1

    def pending(self) -> int:
        with self._lock:
            return len(self._normal) + len(self._donations)

    def regular_count(self, msg: ChatMessage) -> int:
        with self._lock:
            return self._seen_users[msg.key]

    # ---- 선택 ----
    def next_turn(self, now: float | None = None) -> Turn | None:
        now = time.monotonic() if now is None else now
        with self._lock:
            visible = list(self._normal)[-self.settings.visible_window:]
            if self._donations:
                first = self._donations.popleft()
                focus = [first]
                # 같은 사람이 바로 이어서 보낸 후원도 같이 읽는다
                while self._donations and self._donations[0].key == first.key:
                    focus.append(self._donations.popleft())
                return Turn(focus=focus, visible=visible, mood=self._mood(visible))
            if not self._normal:
                return None
            if len(self._normal) <= self.settings.busy_threshold:
                return self._take_all_mode()
            return self._busy_mode(now)

    # 적을 때: 가장 오래된 것부터 전부. 같은 사람 연속 채팅은 묶음.
    def _take_all_mode(self) -> Turn:
        first = self._normal.popleft()
        focus = [first]
        while self._normal and self._normal[0].key == first.key and len(focus) < 4:
            focus.append(self._normal.popleft())
        visible = list(self._normal)[-self.settings.visible_window:]
        return Turn(focus=focus, visible=visible, mood=self._mood(focus + visible))

    # 많을 때: 지나간 채팅은 넘기고, 보이는 것 중 하나를 고른다.
    def _busy_mode(self, now: float) -> Turn:
        s = self.settings
        skipped = 0
        while self._normal and (now - self._normal[0].received_at) > s.stale_seconds:
            self._normal.popleft()
            skipped += 1
        while len(self._normal) > s.visible_window:
            self._normal.popleft()
            skipped += 1
        self.total_skipped += skipped
        visible = list(self._normal)
        if not visible:
            return Turn(focus=[], visible=[], skipped=skipped)
        mood = self._mood(visible)
        candidates = [m for m in visible if not self._is_plain_reaction(m.text)]
        if not candidates:
            # 전부 ㅋㅋ 같은 반응뿐이면 하나하나 답하지 않고 분위기로만 반응
            self._normal.clear()
            self.total_skipped += len(visible)
            return Turn(focus=[], visible=visible, mood=mood, skipped=skipped + len(visible))
        best = max(candidates, key=lambda m: (self._score(m), m.received_at))
        focus = [m for m in visible if m.key == best.key and not self._is_plain_reaction(m.text)][-3:]
        for m in focus:
            self._normal.remove(m)
        # 화면에 남은 순수 반응 채팅은 이미 '본' 것으로 치고 비운다
        for m in [m for m in self._normal if self._is_plain_reaction(m.text)]:
            self._normal.remove(m)
            skipped += 1
            self.total_skipped += 1
        return Turn(focus=focus, visible=visible, mood=mood, skipped=skipped)

    def _score(self, m: ChatMessage) -> float:
        text = m.text
        score = 0.0
        low = text.lower()
        if any(name and name.lower() in low for name in self.settings.streamer_names):
            score += 3
        if any(h in text for h in _QUESTION_HINTS):
            score += 2
        seen = self._seen_users[m.key]
        if seen >= 3:
            score += min(2.0, seen / 5)
        length = len(text.strip())
        if 4 <= length <= 80:
            score += 1
        elif length > 150:
            score -= 1
        return score

    def _mood(self, msgs: list[ChatMessage]) -> str:
        if not msgs:
            return ""
        laughs = sum(1 for m in msgs if _LAUGH.match(m.text.strip() or "x"))
        if laughs >= 3 and laughs >= len(msgs) / 2:
            return "채팅창에 웃음(ㅋㅋ) 반응이 많음"
        texts = Counter(m.text.strip() for m in msgs if m.text.strip())
        if texts:
            word, n = texts.most_common(1)[0]
            if n >= 3:
                return f"같은 채팅 '{word[:20]}'이(가) 여러 번 올라옴"
        return ""

    @staticmethod
    def _is_plain_reaction(text: str) -> bool:
        t = text.strip()
        return bool(_LAUGH.match(t) or _SHORT_REACTION.match(t)) and len(t) <= 20

    def _is_banned(self, text: str) -> bool:
        low = text.lower()
        return any(w and w.lower() in low for w in self.settings.banned_words)
