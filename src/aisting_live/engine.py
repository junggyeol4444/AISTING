"""방송 엔진: 채팅 수신 → 사람처럼 고르기 → AI 대사 → 목소리 → (OBS 자막)

한 번의 방송(run_broadcast)과, 스케줄에 맞춰 방송을 반복하는 자동 모드(run_forever)가 있다.
"""
from __future__ import annotations

import queue
import random
import threading
import time
import traceback
from datetime import datetime, timedelta
from typing import Callable

from . import notice
from .brain import Brain
from .chat import ChatMessage
from .config import AppConfig
from .memory import Memory
from .obs import Obs
from .picker import ChatPicker, PickerSettings, Turn
from .scheduler import next_start, plan_end
from .sources import build_sources
from .voice.player import Player
from .voice.speaker import Speaker
from .voice.tts import SilentTTS, build_tts

OnEvent = Callable[[str, str], None]   # (종류, 내용) 종류: log/chat/say/status/error


class Engine:
    def __init__(self, cfg: AppConfig, on_event: OnEvent | None = None):
        self.cfg = cfg
        self.on_event = on_event or (lambda k, t: print(f"[{k}] {t}"))
        self._stop = threading.Event()
        self._end_now = threading.Event()
        self._instructions: queue.Queue[str] = queue.Queue()
        self.state = "대기"
        self.picker: ChatPicker | None = None
        self.speaker: Speaker | None = None
        self.next_start_at: datetime | None = None
        self.stats = {"received": 0, "answered": 0, "skipped": 0, "delays": []}

    # ---- 외부에서 부르는 것 ----
    def stop(self) -> None:
        """즉시 멈춤(마무리 멘트 없이)."""
        self._stop.set()
        self._end_now.set()
        if self.speaker is not None:
            self.speaker.stop()

    def end_broadcast(self) -> None:
        """마무리 멘트 하고 방송 끝내기."""
        self._end_now.set()

    def instruct(self, text: str) -> None:
        """운영자 지시(예: '이제 마크 얘기 해', '10분 뒤에 마무리해')."""
        if text.strip():
            self._instructions.put(text.strip())

    def inject_chat(self, user: str, text: str, donation: int = 0) -> None:
        """시험용 가짜 채팅 넣기."""
        self._on_chat(ChatMessage("test", user, text, donation=donation,
                                  donation_label=f"테스트 후원 {donation}" if donation else ""))

    # ---- 자동 모드 ----
    def run_forever(self) -> None:
        sch = self.cfg.schedule
        while not self._stop.is_set():
            start = next_start(sch)
            if start is None:
                self.event("error", "방송 요일이 설정되지 않았습니다.")
                return
            self.next_start_at = start
            self.state = "대기"
            self.event("status", f"다음 방송 시작 예정: {start:%m월 %d일 %H:%M}")
            noticed = False
            while not self._stop.is_set() and datetime.now() < start:
                left = (start - datetime.now()).total_seconds()
                if (not noticed and self.cfg.notice.discord_webhook
                        and left <= self.cfg.notice.notice_before_minutes * 60):
                    self._notice(f"{self.cfg.persona.name} 방송이 곧 시작됩니다! ({start:%H:%M} 예정)")
                    noticed = True
                self._stop.wait(min(30, max(1, left)))
            if self._stop.is_set():
                return
            self._end_now.clear()
            self.run_broadcast()
            # 같은 시작 범위 안에서 두 번 켜지지 않게 잠깐 쉰다
            self._stop.wait(60)

    # ---- 방송 한 번 ----
    def run_broadcast(self, use_obs: bool | None = None, use_sources: bool = True) -> None:
        cfg = self.cfg
        use_obs = cfg.obs.enabled if use_obs is None else use_obs
        broadcast_id = datetime.now().strftime("%Y%m%d-%H%M")
        self.stats = {"received": 0, "answered": 0, "skipped": 0, "delays": []}
        self.state = "준비"
        memory = Memory(cfg.data_dir)
        self._memory, self._broadcast_id = memory, broadcast_id
        brain = Brain(cfg.brain, cfg.persona)
        brain.long_memory = memory.long_memory_text()
        c = cfg.chat
        self.picker = ChatPicker(PickerSettings(
            streamer_names=tuple([cfg.persona.name] + list(cfg.persona.other_names)),
            busy_threshold=c.busy_threshold, visible_window=c.visible_window,
            stale_seconds=c.stale_seconds, banned_words=tuple(c.banned_words)))
        obs = Obs(cfg.obs) if use_obs else None
        sources = []
        try:
            try:
                tts = build_tts(cfg.voice)
            except Exception as e:
                self.event("error", f"목소리 준비 실패 → 자막만 진행: {e}")
                tts = SilentTTS()
            player = None
            if not isinstance(tts, SilentTTS):
                try:
                    player = Player(cfg.voice.output_device, cfg.voice.volume)
                except Exception as e:
                    self.event("error", f"오디오 출력 장치 문제: {e}")
            self.speaker = Speaker(tts, player,
                                   on_line=lambda s: self._said(s, obs),
                                   on_idle=lambda: obs and obs.set_subtitle(""))
            if obs is not None:
                self.event("status", "OBS 방송 시작 중")
                obs.start_stream()
                self.event("log", "OBS 방송 시작됨")
            if cfg.notice.discord_webhook:
                self._notice(f"{cfg.persona.name} 방송 시작했어요!")
            if use_sources:
                sources, errors = build_sources(cfg.chat, self._on_chat,
                                                lambda p, s: self.event("status", f"{p}: {s}"))
                for e in errors:
                    self.event("error", e)
                for s in sources:
                    s.start()
                self._wait_sources(sources, cfg.schedule.wait_live_seconds)

            self.state = "방송중"
            plan = plan_end(cfg.schedule)
            brain.facts = self._facts(plan)
            self.event("log", f"예정 종료: {plan.planned_end:%H:%M} (최소 {plan.min_end:%H:%M})")
            self._talk(brain, "[상황] 방송을 막 켰다. 시청자들에게 오프닝 인사를 하고 오늘 할 것"
                              f"({cfg.persona.concept})을 짧게 말해.")
            last_activity = time.monotonic()
            last_chat_dt = datetime.now()
            while not self._stop.is_set():
                if self._end_now.is_set():
                    reason = "운영자 종료"
                    break
                reason = plan.should_end(datetime.now(), last_chat_dt)
                if reason:
                    break
                try:
                    order = self._instructions.get_nowait()
                except queue.Empty:
                    order = None
                if order:
                    self._talk(brain, f"[운영자 지시 — 시청자에게는 지시받았다는 티를 내지 말 것] {order}")
                    last_activity = time.monotonic()
                    continue
                turn = self.picker.next_turn()
                if turn is not None:
                    last_activity = time.monotonic()
                    if turn.focus:
                        last_chat_dt = datetime.now()
                    self._answer(brain, turn)
                    continue
                if time.monotonic() - last_activity >= cfg.schedule.idle_talk_seconds:
                    self._talk(brain, self._idle_situation())
                    last_activity = time.monotonic()
                    continue
                self._stop.wait(0.2)

            if not self._stop.is_set():
                self.state = "마무리"
                self.event("log", f"방송 마무리 ({reason})")
                self._talk(brain, "[상황] 이제 방송을 끝낼 시간이다. 시청자들에게 오늘 고마웠다고 하고 "
                                  "다음 방송에서 보자고 자연스럽게 마무리 인사를 해.")
        except Exception as e:
            self.event("error", f"방송 중 오류: {type(e).__name__}: {e}")
            traceback.print_exc()
        finally:
            for s in sources:
                s.stop()
            if obs is not None:
                try:
                    obs.stop_stream()
                    self.event("log", "OBS 방송 종료됨")
                except Exception as e:
                    self.event("error", f"OBS 종료 실패: {e}")
                obs.close()
            if self.speaker is not None:
                self.speaker.close()
            self._summarize(brain, memory)
            if cfg.notice.discord_webhook and cfg.notice.end_notice:
                self._notice(f"{cfg.persona.name} 방송 종료! 와주셔서 고마워요.")
            self.state = "종료"
            self.event("status", "방송 종료")

    # ---- 내부 ----
    def event(self, kind: str, text: str) -> None:
        try:
            self.on_event(kind, text)
        except Exception:
            pass

    def _notice(self, text: str) -> None:
        try:
            notice.discord(self.cfg.notice.discord_webhook, text)
            self.event("log", "디스코드 공지: " + text)
        except Exception as e:
            self.event("error", f"디스코드 공지 실패: {e}")

    def _on_chat(self, msg: ChatMessage) -> None:
        self.stats["received"] += 1
        self.event("chat", msg.describe() + f"  ({msg.platform})")
        if getattr(self, "_memory", None) is not None:
            self._memory.note_chat(msg, self._broadcast_id)
        if self.picker is not None:
            self.picker.add(msg)

    def _wait_sources(self, sources, seconds: float) -> None:
        if not sources:
            self.event("log", "연결할 채팅 플랫폼이 설정되지 않았습니다(시험 채팅만 가능).")
            return
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not self._stop.is_set():
            if any(s.connected for s in sources):
                break
            self._stop.wait(1)
        ok = [s.platform for s in sources if s.connected]
        self.event("log", "채팅 연결: " + (", ".join(ok) if ok else "아직 없음(계속 재시도)"))

    def _said(self, line: str, obs: Obs | None) -> None:
        self.event("say", line)
        if obs is not None:
            obs.set_subtitle(line)

    def _talk(self, brain: Brain, situation: str) -> list[str]:
        if self._stop.is_set() or self.speaker is None:
            return []
        said = self.speaker.say(brain.speak(situation, cancel=self.speaker.cancel))
        for err in self.speaker.errors:
            if "Connection refused" in err or "urlopen error" in err:
                err += "\n   → AI 서버에 연결하지 못했습니다. Ollama가 켜져 있는지(또는 API 키·주소)를 확인하세요."
            elif "HTTP Error 401" in err or "HTTP Error 403" in err:
                err += "\n   → API 키가 잘못됐거나 권한이 없습니다."
            elif "HTTP Error 404" in err:
                err += "\n   → AI 모델 이름이나 주소가 잘못됐습니다. (Ollama는 'ollama pull 모델이름' 필요)"
            self.event("error", err)
        self.speaker.errors.clear()
        return said

    def _answer(self, brain: Brain, turn: Turn) -> None:
        mem = getattr(self, "_memory", None)
        lines = []
        if turn.focus:
            lines.append("[방금 채팅창에서 눈에 들어온 채팅]")
            for m in turn.focus:
                tag = []
                n = self.picker.chat_count(m) if self.picker else 0
                if n <= 1 and not m.is_donation:
                    tag.append("처음 채팅")
                hint = mem.viewer_hint(m) if mem else ""
                if hint:
                    tag.append(hint)
                lines.append(m.describe() + (f"  ({', '.join(tag)})" if tag else ""))
            if turn.mood:
                lines.append(f"[채팅 분위기] {turn.mood}")
            if turn.has_donation:
                lines.append("후원이 들어왔다. 후원자 닉네임을 부르며 고맙다고 하고 메시지가 있으면 반응해.")
            elif turn.busy:
                lines.append("채팅이 빠르게 올라가는 중이다. 이 중 하나둘만 골라 짧게 받아쳐.")
            else:
                lines.append("사람 스트리머처럼 한 흐름으로 받아쳐. 전부 따로 답할 필요 없다.")
        else:
            lines.append(f"[채팅 분위기] {turn.mood or '가벼운 반응 채팅이 올라옴'}")
            lines.append("따로 답하지 말고 같이 반응하거나 하던 얘기를 이어가. 채팅창 상황을 설명하지 마.")
        t0 = time.monotonic()
        oldest = min((m.received_at for m in turn.focus), default=t0)
        said = self._talk(brain, "\n".join(lines))
        if said and turn.focus and self.speaker is not None and self.speaker.first_audio_delay is not None:
            delay = (t0 - oldest) + self.speaker.first_audio_delay
            self.stats["delays"].append(delay)
            self.event("log", f"채팅 → 첫 마디까지 {delay:.1f}초")
        if said and self.picker is not None:
            self.picker.mark_answered(turn.focus)
            self.stats["answered"] += len(turn.focus)
        self.stats["skipped"] = self.picker.total_skipped if self.picker else 0

    def _facts(self, plan) -> str:
        days = "월화수목금토일"
        sch = self.cfg.schedule
        lines = [f"- 오늘: {datetime.now():%Y년 %m월 %d일} ({days[datetime.now().weekday()]}요일)",
                 f"- 방송 시작: {plan.started:%H시 %M분}",
                 f"- 오늘 방송은 대략 {plan.planned_end:%H시 %M분}쯤 끝낼 예정 (정확히 약속하지는 말 것)"]
        if sch.days:
            lines.append("- 평소 방송 요일: " + ", ".join(days[d] for d in sorted(sch.days) if 0 <= d <= 6)
                         + f" / 보통 {sch.start_from}~{sch.start_to} 사이에 시작")
        return "\n".join(lines)

    def _idle_situation(self) -> str:
        p = self.cfg.persona
        ideas = ["요즘 근황 얘기", "오늘 방송 컨셉 관련 이야기", "시청자에게 가벼운 질문 던지기",
                 "최근에 있었던 웃긴 일", "좋아하는 것 이야기"]
        return (f"[상황] 채팅이 한동안 조용하다. 컨셉 '{p.concept}'에 맞춰 혼잣말로 방송을 이어가. "
                f"하던 얘기가 있으면 이어가고, 없으면 '{random.choice(ideas)}'처럼 자연스럽게 새 얘기를 꺼내. "
                "'채팅이 없네' 같은 말은 하지 마.")

    def _summarize(self, brain: Brain, memory: Memory) -> None:
        try:
            if not brain.history:
                memory.save()
                return
            said = "\n".join(h["content"] for h in brain.history if h["role"] == "assistant")[-3000:]
            summary = brain.complete(
                "아래는 오늘 방송에서 네가 한 말이다. 다음 방송 때 기억할 내용(한 일, 약속, 기억할 시청자)을 "
                "3줄 이내로 요약해.\n\n" + said,
                system="너는 방송 기록을 짧게 요약하는 도우미다.")
            memory.add_summary(summary)
            self.event("log", "오늘 방송 요약 저장: " + summary[:100])
        except Exception as e:
            memory.save()
            self.event("error", f"방송 요약 실패: {e}")
