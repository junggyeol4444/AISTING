"""방송 엔진: 채팅 수신 → 사람처럼 고르기 → AI 대사 → 목소리 → (OBS 자막)

한 번의 방송(run_broadcast)과, 스케줄에 맞춰 방송을 반복하는 자동 모드(run_forever)가 있다.
"""
from __future__ import annotations

import os
import queue
import random
import threading
import time
import traceback
from datetime import datetime, timedelta
from typing import Callable

from . import notice
from .brain import Brain
from .chat import ChatMessage, clean_chat_text
from .config import AppConfig
from .memory import Memory
from .obs import Obs
from .picker import ChatPicker, PickerSettings, Turn
from .scheduler import next_start, plan_end
from .sources import build_sources
from .voice.player import Player
from .voice.speaker import Speaker
from .voice.tts import SilentTTS, build_tts

def spoken_time(t: datetime, round_to: int = 0) -> str:
    """'오후 3시 반'처럼 사람이 말하는 시각."""
    if round_to:
        m = int(round((t.hour * 60 + t.minute) / round_to) * round_to)
        t = t.replace(hour=(m // 60) % 24, minute=m % 60)
    h = t.hour
    ampm = "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁" if h < 22 else "밤"
    h12 = h % 12 or 12
    mm = "" if t.minute == 0 else " 반" if t.minute == 30 else f" {t.minute}분"
    return f"{ampm} {h12}시{mm}"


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
    def _last_broadcast_file(self) -> str:
        return os.path.join(self.cfg.data_dir, "last_broadcast.txt")

    def _last_broadcast_date(self):
        try:
            with open(self._last_broadcast_file(), encoding="utf-8") as f:
                return datetime.strptime(f.read().strip(), "%Y-%m-%d").date()
        except Exception:
            return None

    def run_forever(self) -> None:
        sch = self.cfg.schedule
        after = None
        last = self._last_broadcast_date()
        if last is not None and last >= datetime.now().date():
            # 오늘 이미 방송했으면(프로그램이 재시작된 경우 포함) 내일부터
            after = datetime.combine(last + timedelta(days=1), datetime.min.time())
        while not self._stop.is_set():
            start = next_start(sch, after)
            if start is None:
                self.event("error", "방송 요일이 설정되지 않았습니다.")
                return
            if random.random() < sch.rest_day_chance:
                self.event("status", f"{start:%m월 %d일}은 쉬는 날로 정함(가끔 쉬기)")
                after = datetime.combine(start.date() + timedelta(days=1), datetime.min.time())
                continue
            after = None
            self.next_start_at = start
            self.state = "대기"
            self.event("status", f"다음 방송 시작 예정: {start:%m월 %d일 %H:%M}")
            noticed = False
            while not self._stop.is_set() and datetime.now() < start:
                left = (start - datetime.now()).total_seconds()
                if (not noticed and self.cfg.notice.discord_webhook
                        and left <= self.cfg.notice.notice_before_minutes * 60):
                    self._notice("before", Brain(self.cfg.brain, self.cfg.persona),
                                 f"{self.cfg.persona.name} 방송이 곧 시작됩니다! ({start:%H:%M} 예정)",
                                 f"방송 시작 예정 시각: {spoken_time(start)}")
                    noticed = True
                self._stop.wait(min(30, max(1, left)))
            if self._stop.is_set():
                return
            self._end_now.clear()
            try:
                self.run_broadcast()
            except Exception as e:   # 한 번 실패해도 자동 모드는 계속 돈다
                self.event("error", f"방송 실패: {e}")
            # 하루 한 번: 다음 방송은 시작한 날의 다음 날부터
            after = datetime.combine(start.date() + timedelta(days=1), datetime.min.time())

    # ---- 방송 한 번 ----
    def run_broadcast(self, use_obs: bool | None = None, use_sources: bool = True) -> None:
        cfg = self.cfg
        sch = cfg.schedule
        use_obs = cfg.obs.enabled if use_obs is None else use_obs
        broadcast_id = datetime.now().strftime("%Y%m%d-%H%M")
        self.stats = {"received": 0, "answered": 0, "skipped": 0, "delays": []}
        self.state = "준비"
        self._end_now.clear()
        try:
            if not use_sources:      # 시험 방송은 '오늘 방송함'으로 치지 않음
                raise RuntimeError
            os.makedirs(cfg.data_dir, exist_ok=True)
            with open(self._last_broadcast_file(), "w", encoding="utf-8") as f:
                f.write(datetime.now().strftime("%Y-%m-%d"))
        except Exception:
            pass
        memory = Memory(cfg.data_dir)
        self._memory, self._broadcast_id = memory, broadcast_id
        self._donations: list[str] = []
        brain = Brain(cfg.brain, cfg.persona)
        brain.long_memory = memory.long_memory_text()
        if os.environ.get("AISTING_DEBUG"):
            brain.on_debug = lambda t: self.event("log", "[확인] " + t)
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
            problem = getattr(tts, "korean_problem", lambda: "")()
            if problem:
                self.event("error", problem)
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
                obs.set_scene(cfg.obs.scene_warmup)
                self.event("status", "OBS 방송 시작 중")
                obs.start_stream()
                self.event("log", "OBS 방송 시작됨")
            if cfg.notice.discord_webhook:
                self._notice("start", brain, f"{cfg.persona.name} 방송 시작했어요!", "")
            if use_sources:
                sources, errors = build_sources(cfg.chat, self._on_chat,
                                                lambda p, s: self.event("status", f"{p}: {s}"))
                for e in errors:
                    self.event("error", e)
                for s in sources:
                    s.start()
                self._wait_sources(sources, sch.wait_live_seconds)

            plan = plan_end(sch)
            brain.facts = self._facts(plan)
            self.event("log", f"예정 종료: {plan.planned_end:%H:%M} (최소 {plan.min_end:%H:%M})")
            # 워밍업: 켜자마자 떠들지 않는다. 세팅하는 척하며 들어오는 사람만 맞이.
            warmup = sch.warmup_seconds if use_sources else min(sch.warmup_seconds, 5)  # 시험 방송은 짧게
            phase = "warmup" if warmup > 0 else "opening"
            self.state = "워밍업" if phase == "warmup" else "방송중"
            if phase == "warmup":
                self._talk(brain, "[상황] 방송 화면은 켰는데 아직 본격 시작 전이다. 세팅 만지는 중.")
            phase_started = time.monotonic()
            wind_started = 0.0
            reason = ""
            last_activity = time.monotonic()
            last_chat_dt = datetime.now()
            while not self._stop.is_set():
                now_m = time.monotonic()
                if phase == "warmup" and (now_m - phase_started >= warmup or self._end_now.is_set()):
                    phase = "opening"
                if phase == "opening":
                    phase, self.state = "live", "방송중"
                    if obs is not None:
                        obs.set_scene(cfg.obs.scene_live)
                    self._talk(brain, f"[상황] 이제 본격적으로 방송 시작. 오늘 할 것: {cfg.persona.concept}")
                    last_activity = time.monotonic()
                    continue
                if phase == "live":
                    reason = "운영자 종료" if self._end_now.is_set() else plan.should_end(datetime.now(), last_chat_dt)
                    if reason:
                        phase, self.state, wind_started = "winddown", "마무리 중", time.monotonic()
                        self._end_now.clear()
                        self.event("log", f"마무리 예고 ({reason})")
                        brain.facts += "\n- 곧 방송을 끝낼 예정이다(몇 분 안에)."
                        self._talk(brain, "[상황] 슬슬 방송을 마무리할 때가 됐다. 끝내기 전에 곧 끝낸다고만 말해 둔다.")
                        last_activity = time.monotonic()
                        continue
                if phase == "winddown" and (self._end_now.is_set()
                                            or now_m - wind_started >= sch.wind_down_minutes * 60):
                    break
                try:
                    order = self._instructions.get_nowait()
                except queue.Empty:
                    order = None
                if order:
                    self._talk(brain, f"[운영자 지시 — 시청자에게는 지시받았다는 티를 내지 말 것] {order}")
                    last_activity = time.monotonic()
                    continue
                self._in_turn = True
                turn = self.picker.next_turn()
                if turn is not None:
                    last_activity = time.monotonic()
                    if turn.focus:
                        last_chat_dt = datetime.now()
                    try:
                        self._answer(brain, turn)
                    finally:
                        self._in_turn = False
                    continue
                self._in_turn = False
                if phase != "warmup" and time.monotonic() - last_activity >= sch.idle_talk_seconds:
                    self._talk(brain, self._idle_situation())
                    last_activity = time.monotonic()
                    continue
                self._stop.wait(0.2)

            if not self._stop.is_set():
                self.state = "마무리"
                if obs is not None:
                    obs.set_scene(cfg.obs.scene_ending)
                self.event("log", f"방송 마무리 ({reason or '운영자 종료'})")
                nxt = self._next_broadcast_text()
                if nxt:
                    brain.facts += f"\n- 다음 방송: {nxt}"
                self._talk(brain, "[상황] 이제 방송을 끝낸다. 마지막 인사.")
                if obs is not None:
                    self._stop.wait(3)   # 마지막 말이 송출되도록 잠깐 기다림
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
            if use_sources:            # 시험 방송은 기억(지난 방송 요약)에 남기지 않음
                self._summarize(brain, memory)
            if cfg.notice.discord_webhook and cfg.notice.end_notice:
                nxt = self._next_broadcast_text()
                self._notice("end", brain, f"{cfg.persona.name} 방송 종료! 와주셔서 고마워요."
                             + (f" 다음 방송은 {nxt}" if nxt else ""),
                             f"다음 방송: {nxt}" if nxt else "")
            self.state = "종료"
            self.event("status", "방송 종료")

    def _next_broadcast_text(self) -> str:
        if not self.cfg.schedule.days:
            return ""
        nxt = next_start(self.cfg.schedule, datetime.now() + timedelta(hours=6))
        if nxt is None:
            return ""
        days = "월화수목금토일"
        return f"{days[nxt.weekday()]}요일 {spoken_time(nxt.replace(minute=0))}쯤"

    # ---- 내부 ----
    def event(self, kind: str, text: str) -> None:
        try:
            self.on_event(kind, text)
        except Exception:
            pass
        try:   # 방송 기록 파일: data_dir/logs/날짜.log
            d = os.path.join(self.cfg.data_dir, "logs")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, datetime.now().strftime("%Y-%m-%d") + ".log"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%H:%M:%S} [{kind}] {text}\n")
        except Exception:
            pass

    def _notice(self, kind: str, brain: Brain | None, fallback: str, facts: str) -> None:
        text = fallback
        if self.cfg.notice.ai_text and brain is not None:
            ask = {"before": "곧 방송을 시작한다는 디스코드 공지",
                   "start": "방금 방송을 켰다는 디스코드 공지",
                   "end": "방송을 끝냈다는 디스코드 공지(와줘서 고맙다는 말 포함)"}[kind]
            try:
                t = brain.complete(
                    f"{ask}를 방송인 본인 말투로 1~2문장 써줘. 매번 다른 표현으로. 사실 정보는 아래만 사용.\n"
                    f"{facts or '(추가 정보 없음)'}\n공지 문장만 출력해.",
                    system=brain.system_prompt()).strip().strip('"')
                from .brain import FOREIGN_SCRIPT, is_banned_output
                t = FOREIGN_SCRIPT.sub("", t).strip()
                if 5 <= len(t) <= 300 and not is_banned_output(t, self.cfg.brain.output_banned_words):
                    text = t
            except Exception as e:
                self.event("error", f"공지 문구 생성 실패 → 기본 문구 사용: {e}")
        try:
            notice.discord(self.cfg.notice.discord_webhook, text)
            self.event("log", "디스코드 공지: " + text)
        except Exception as e:
            self.event("error", f"디스코드 공지 실패: {e}")

    def _on_chat(self, msg: ChatMessage) -> None:
        msg.text = clean_chat_text(msg.text)   # 이모티콘 코드·링크·너무 긴 채팅 정리
        self.stats["received"] += 1
        self.event("chat", msg.describe() + f"  ({msg.platform})")
        if getattr(self, "_memory", None) is not None and msg.platform != "test":
            self._memory.note_chat(msg, self._broadcast_id)   # 시험 채팅은 단골 기록에 안 넣음
        if msg.is_donation and hasattr(self, "_donations") and msg.platform != "test":
            self._donations.append(f"{msg.user} {msg.donation_label}")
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

    def _talk(self, brain: Brain, situation: str, chat_texts: list[str] | None = None) -> list[str]:
        if self._stop.is_set() or self.speaker is None:
            return []
        if brain.on_debug:
            brain.on_debug("상황 → " + situation.replace("\n", " / "))
        said = self.speaker.say(brain.speak(situation, cancel=self.speaker.cancel, chat_texts=chat_texts))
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
            lines.append("[후원]" if turn.has_donation else "[채팅창]")
            for m in turn.focus:
                tag = []
                n = self.picker.chat_count(m) if self.picker else 0
                if n <= 1 and not m.is_donation:
                    tag.append("처음 채팅")
                hint = mem.viewer_hint(m) if mem else ""
                if hint:
                    tag.append(hint)
                body = m.text or "(메시지 없음)"
                head = f"{m.user} ({m.donation_label or '후원'})" if m.is_donation else m.user
                lines.append(f"{head}: {body}" + (f" ({', '.join(tag)})" if tag else ""))
            if turn.busy and not turn.has_donation:
                lines.append("(채팅이 빠르게 올라가는 중)")
        else:
            lines.append(f"[채팅창 분위기] {turn.mood or '가벼운 반응 채팅이 올라옴'}")
        t0 = time.monotonic()
        oldest = min((m.received_at for m in turn.focus), default=t0)
        said = self._talk(brain, "\n".join(lines), [m.text for m in turn.focus if m.text])
        if turn.has_donation and not self._stop.is_set():
            said += self._ensure_thanks(brain, turn, said)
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
        lines = [f"- 오늘: {datetime.now():%m월 %d일} {days[datetime.now().weekday()]}요일",
                 f"- 방송 시작: {spoken_time(plan.started)}",
                 f"- 오늘은 대략 {spoken_time(plan.planned_end, round_to=30)}쯤까지 할 생각 (정확히 약속하지 않음)"]
        if sch.days:
            lines.append("- 평소 방송 요일: " + ", ".join(days[d] for d in sorted(sch.days) if 0 <= d <= 6)
                         + f" / 보통 {sch.start_from}~{sch.start_to} 사이에 시작")
        return "\n".join(lines)

    _THANKS_WORDS = ("감사", "고마", "땡큐", "고맙")

    def _ensure_thanks(self, brain: Brain, turn: Turn, said: list[str]) -> list[str]:
        """후원·구독엔 사람 스트리머는 꼭 고맙다고 한다. AI 답에 감사가 빠졌으면 짧게 덧붙인다."""
        if any(w in line for line in said for w in self._THANKS_WORDS) or self.speaker is None:
            return []
        names = []
        for m in turn.focus:
            if m.is_donation and m.user not in names:
                names.append(m.user)
        who = " ".join(f"{n}님" for n in names[:3])
        sub = all(m.kind == "subscription" for m in turn.focus if m.is_donation)
        line = random.choice([f"{who} 구독 감사합니다!", f"{who} 구독 고마워요!"] if sub else
                             [f"{who} 감사합니다!", f"{who} 고마워요!", f"{who} 후원 감사해요!"])
        extra = self.speaker.say(iter([line]))
        from .brain import _norm
        brain.recent_said.extend(_norm(x) for x in extra)
        return extra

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
            if getattr(self, "_donations", None):
                said += "\n[오늘 후원] " + ", ".join(self._donations[:20])
            summary = brain.complete(
                "아래는 오늘 방송에서 네가 한 말이다. 다음 방송 때 기억할 내용(한 일, 약속, 기억할 시청자)을 "
                "3줄 이내로 요약해.\n\n" + said,
                system="너는 방송 기록을 짧게 요약하는 도우미다.")
            memory.add_summary(summary)
            self.event("log", "오늘 방송 요약 저장: " + summary[:100])
        except Exception as e:
            memory.save()
            self.event("error", f"방송 요약 실패: {e}")
