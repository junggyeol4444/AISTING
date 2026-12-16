"""사람 스트리머처럼 채팅을 읽는 선택기.

사람이 채팅을 보는 방식을 그대로 따른다.
- 말을 하다가 틈이 나면 채팅창을 한 번 '훑어본다'(glance).
- 채팅이 적으면: 쌓인 채팅을 전부 보고, 한 흐름으로 받아친다(인사 여러 개는 한 번에).
- 채팅이 많으면: 지금 화면에 보이는 것 중 눈에 띄는 2~3개만 집는다.
  나머지는 '본 것'으로 치고 다시 돌아가 읽지 않는다.
- 후원은 절대 버리지 않고 가장 먼저 읽는다.
- 방금 답한 사람보다 아직 못 챙긴 사람을 먼저 본다.
- 이름 부름, 질문, 처음 온 사람의 인사, 단골은 눈에 잘 띈다.
- ㅋㅋ 같은 반응은 따로 답하지 않고 분위기로만 느낀다.
- 금지어가 들어간 채팅(악플)은 무시한다.
"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field

from .chat import EMOTE_ONLY, ChatMessage

_LAUGH = re.compile(r"^[ㅋㅎㄱㄲzZ~!?.\s]+$")
_SHORT_REACTION = re.compile(r"^[ㅠㅜㄷㅇㄴ?!~.\s]+$")
_GREETING = re.compile(r"^(ㅎㅇ+|하이+|ㅂㅇ|하위|안녕|안뇽|ㅎㅇㅎㅇ|hi|hello|어서|왔|입장|등장)", re.I)
_QUESTION_HINTS = ("?", "뭐", "왜", "어떻게", "언제", "어디", "누구", "몇", "할까", "하나요",
                   "인가요", "나요", "가요", "냐", "니")


def is_plain_reaction(text: str) -> bool:
    t = text.strip()
    if t == EMOTE_ONLY:
        return True       # 이모티콘만 친 채팅은 ㅋㅋ처럼 반응으로만 본다
    return bool(_LAUGH.match(t) or _SHORT_REACTION.match(t)) and len(t) <= 20


def is_greeting(text: str) -> bool:
    return bool(_GREETING.match(text.strip())) and len(text.strip()) <= 15


@dataclass
class PickerSettings:
    streamer_names: tuple[str, ...] = ("아이스팅",)
    busy_threshold: int = 6          # 쌓인 채팅이 이보다 많으면 '많을 때' 방식
    visible_window: int = 15         # 많을 때 화면에 보인다고 보는 최근 채팅 수
    stale_seconds: float = 25.0      # 많을 때 이보다 오래된 채팅은 이미 흘러간 것
    max_pick: int = 3                # 한 번 훑을 때 집는 채팅 수(많을 때)
    max_take_all: int = 6            # 적을 때 한 번에 보는 최대 수
    recent_answer_seconds: float = 90.0  # 이 시간 안에 답한 사람은 뒤로
    max_buffer: int = 500
    banned_words: tuple[str, ...] = ()


@dataclass
class Turn:
    """채팅창을 한 번 훑어본 결과."""
    focus: list[ChatMessage]                 # 이번에 받아칠 채팅들(여러 사람일 수 있음)
    mood: str = ""                           # 예: "웃음(ㅋㅋ) 반응이 많음"
    skipped: int = 0                         # 이번에 보고 넘긴 채팅 수
    busy: bool = False                       # 채팅이 많은 상황인지
    greetings: list[ChatMessage] = field(default_factory=list)  # focus 중 인사

    @property
    def has_donation(self) -> bool:
        return any(m.is_donation for m in self.focus)


class ChatPicker:
    def __init__(self, settings: PickerSettings | None = None):
        self.settings = settings or PickerSettings()
        self._lock = threading.Lock()
        self._normal: deque[ChatMessage] = deque()
        self._donations: deque[ChatMessage] = deque()
        self._seen_users: Counter[str] = Counter()
        self._last_answered: dict[str, float] = {}
        self.total_received = 0
        self.total_skipped = 0

    # ---- 입력 ----
    def add(self, msg: ChatMessage) -> None:
        text = (msg.text or "").strip()
        with self._lock:
            self.total_received += 1
            self._seen_users[msg.key] += 1
            if msg.is_donation:
                self._donations.append(msg)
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

    def chat_count(self, msg: ChatMessage) -> int:
        with self._lock:
            return self._seen_users[msg.key]

    def mark_answered(self, msgs: list[ChatMessage], now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            for m in msgs:
                self._last_answered[m.key] = now

    # ---- 훑어보기 ----
    def next_turn(self, now: float | None = None) -> Turn | None:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._donations:
                return self._donation_turn()
            if not self._normal:
                return None
            if len(self._normal) <= self.settings.busy_threshold:
                return self._quiet_glance(now)
            return self._busy_glance(now)

    def _donation_turn(self) -> Turn:
        focus = [self._donations.popleft()]
        while self._donations and len(focus) < 3:
            focus.append(self._donations.popleft())
        return Turn(focus=focus, mood=self._mood(list(self._normal)[-self.settings.visible_window:]))

    # 적을 때: 쌓인 채팅을 다 본다. ㅋㅋ만 있으면 분위기로만.
    def _quiet_glance(self, now: float) -> Turn:
        seen = []
        while self._normal and len(seen) < self.settings.max_take_all:
            seen.append(self._normal.popleft())
        focus = [m for m in seen if not is_plain_reaction(m.text)]
        mood = self._mood(seen)
        if not focus:
            if len(seen) == 1:
                return None   # ㅋㅋ 한 줄은 보고 넘어간다(하던 말 계속)
            return Turn(focus=[], mood=mood or "웃음/짧은 반응이 몇 개 올라옴")
        return Turn(focus=focus, mood=mood, greetings=[m for m in focus if is_greeting(m.text)])

    # 많을 때: 흘러간 건 넘기고, 화면에 보이는 것 중 눈에 띄는 몇 개만.
    def _busy_glance(self, now: float) -> Turn:
        s = self.settings
        skipped = 0
        while self._normal and (now - self._normal[0].received_at) > s.stale_seconds:
            self._normal.popleft()
            skipped += 1
        visible = list(self._normal)[-s.visible_window:]
        skipped += len(self._normal) - len(visible)
        self._normal.clear()          # 한 번 훑은 채팅으로는 돌아가지 않는다
        mood = self._mood(visible)
        candidates = [m for m in visible if not is_plain_reaction(m.text)]
        # 같은 사람이 여러 줄 쳤으면 가장 최근 것 기준으로 묶음
        by_user: dict[str, list[ChatMessage]] = {}
        for m in candidates:
            by_user.setdefault(m.key, []).append(m)
        ranked = sorted(by_user.values(), key=lambda ms: (self._score(ms[-1], now), ms[-1].received_at),
                        reverse=True)
        focus: list[ChatMessage] = []
        greetings_taken = 0
        for ms in ranked:
            if len(focus) >= s.max_pick:
                break
            last = ms[-1]
            if is_greeting(last.text):
                if greetings_taken >= 2:   # 인사가 쏟아지면 두어 명만 받아준다
                    continue
                greetings_taken += 1
            focus.extend(ms[-2:])
        focus.sort(key=lambda m: m.received_at)
        skipped += len(visible) - len(focus)
        self.total_skipped += skipped
        return Turn(focus=focus, mood=mood, skipped=skipped, busy=True,
                    greetings=[m for m in focus if is_greeting(m.text)])

    def _score(self, m: ChatMessage, now: float) -> float:
        text = m.text
        low = text.lower()
        score = 0.0
        if any(name and name.lower() in low for name in self.settings.streamer_names):
            score += 3
        if any(h in text for h in _QUESTION_HINTS):
            score += 2
        seen = self._seen_users[m.key]
        if is_greeting(text):
            score += 1.5 if seen <= 2 else 0.3   # 처음 온 사람 인사는 눈에 띈다
        elif seen >= 5:
            score += 1                           # 단골
        length = len(text.strip())
        if 4 <= length <= 60:
            score += 1
        elif length > 120:
            score -= 1
        last = self._last_answered.get(m.key)
        if last is not None and now - last < self.settings.recent_answer_seconds:
            score -= 2.5                         # 방금 답한 사람은 뒤로
        return score

    def _mood(self, msgs: list[ChatMessage]) -> str:
        if not msgs:
            return ""
        laughs = sum(1 for m in msgs if _LAUGH.match(m.text.strip() or "x"))
        if laughs >= 3 and laughs >= len(msgs) / 3:
            return "웃음(ㅋㅋ) 반응이 많음"
        emotes = sum(1 for m in msgs if m.text.strip() == EMOTE_ONLY)
        if emotes >= 3 and emotes >= len(msgs) / 3:
            return "이모티콘 반응이 많음"
        texts = Counter(m.text.strip() for m in msgs if m.text.strip())
        if texts:
            word, n = texts.most_common(1)[0]
            if n >= 3:
                return f"'{word[:20]}' 같은 채팅이 여러 개"
        return ""

    def _is_banned(self, text: str) -> bool:
        low = text.lower()
        return any(w and w.lower() in low for w in self.settings.banned_words)
