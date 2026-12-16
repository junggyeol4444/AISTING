import json
import random
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.config import AppConfig, ScheduleConfig
from aisting_live.engine import Engine
from aisting_live.scheduler import next_start, plan_end

PROMPTS = []


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]["content"]
        PROMPTS.append(last)
        if last.startswith("[채팅창]") or last.startswith("[후원]"):
            nick = last.split("\n")[1].split(":")[0].split("] ")[-1]
            reply = f"{nick.split(' (')[0]}님 답변."
        elif "본격적으로 방송 시작" in last:
            reply = "안녕하세요 여러분! 오늘도 시작합니다."
        elif "이제 방송을 끝낸다" in last:
            reply = "오늘 고마웠어요. 다음에 봐요!"
        else:
            reply = "음, 그건 그렇고요."
        self.send_response(200)
        self.end_headers()
        for ch in reply:
            self.wfile.write((json.dumps({"message": {"content": ch}}) + "\n").encode())
        self.wfile.write(b'{"done": true}\n')


class EngineTests(unittest.TestCase):
    def test_full_broadcast_with_test_chats(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = AppConfig()
        cfg.brain.ollama_url = f"http://127.0.0.1:{server.server_address[1]}"
        cfg.voice.engine = "none"
        cfg.schedule.min_minutes = 0
        cfg.schedule.max_minutes = 600
        cfg.schedule.idle_talk_seconds = 999
        cfg.schedule.warmup_seconds = 1
        cfg.schedule.wind_down_minutes = 0
        cfg.data_dir = tempfile.mkdtemp()
        events = []
        eng = Engine(cfg, on_event=lambda k, t: events.append((k, t)))
        th = threading.Thread(target=eng.run_broadcast, kwargs={"use_obs": False, "use_sources": False},
                              daemon=True)
        th.start()
        deadline = time.time() + 10
        while eng.state not in ("워밍업", "방송중") and time.time() < deadline:
            time.sleep(0.05)
        eng.inject_chat("철수", "오늘 뭐 해요?")
        eng.inject_chat("영희", "형 힘내", donation=1000)
        time.sleep(0.2)
        deadline = time.time() + 30
        while eng.stats["answered"] < 2 and time.time() < deadline:
            time.sleep(0.1)
        eng.end_broadcast()
        th.join(30)
        server.shutdown()
        said = [t for k, t in events if k == "say"]
        self.assertTrue(any("시작합니다" in s for s in said), said)
        self.assertTrue(any("영희님" in s for s in said), said)
        self.assertTrue(any("철수님" in s for s in said), said)
        self.assertTrue(any("다음에 봐요" in s for s in said), said)
        self.assertEqual(eng.state, "종료")
        self.assertFalse((Path(cfg.data_dir) / "memory.json").exists())   # 시험 방송은 기억에 안 남김
        self.assertTrue(list((Path(cfg.data_dir) / "logs").glob("*.log")))
        self.assertFalse((Path(cfg.data_dir) / "last_broadcast.txt").exists())   # 시험 방송은 기록 안 함
        states = [t for k, t in events if k == "log"]
        self.assertTrue(any("마무리 예고" in t for t in states), states)
        # 후원이 일반 채팅보다 먼저 읽혀야 함 (둘 다 대기 중이었을 때)
        donation_prompt = next(i for i, p in enumerate(PROMPTS) if "후원" in p and "영희" in p)
        normal_prompt = next(i for i, p in enumerate(PROMPTS) if "철수" in p and p.startswith("[채팅창]"))
        self.assertLess(min(donation_prompt, normal_prompt), 3)


class ThanksTests(unittest.TestCase):
    def test_adds_thanks_when_ai_forgot(self):
        from aisting_live.chat import ChatMessage
        from aisting_live.picker import Turn
        cfg = AppConfig()
        cfg.data_dir = tempfile.mkdtemp()
        eng = Engine(cfg, on_event=lambda k, t: None)

        class FakeSpeaker:
            def __init__(self):
                self.lines = []

            def say(self, lines):
                out = list(lines)
                self.lines += out
                return out

        class FakeBrain:
            recent_said = []
        eng.speaker = FakeSpeaker()
        turn = Turn(focus=[ChatMessage("chzzk", "영희", "화이팅", kind="donation")])
        extra = eng._ensure_thanks(FakeBrain(), turn, ["영희님 화이팅 받았어요!"])
        self.assertEqual(len(extra), 1)
        self.assertIn("영희님", extra[0])
        self.assertEqual(eng._ensure_thanks(FakeBrain(), turn, ["영희님 후원 감사합니다!"]), [])


class MemoryTests(unittest.TestCase):
    def test_real_broadcast_saves_summary_and_viewers(self):
        from aisting_live.chat import ChatMessage
        from aisting_live.memory import Memory
        cfg = AppConfig()
        cfg.data_dir = tempfile.mkdtemp()
        eng = Engine(cfg, on_event=lambda k, t: None)
        mem = Memory(cfg.data_dir)
        eng._memory, eng._broadcast_id, eng._donations = mem, "b1", []
        eng._on_chat(ChatMessage("chzzk", "철수", "하이", user_id="u1"))
        eng._on_chat(ChatMessage("test", "가짜", "하이"))

        class FakeBrain:
            history = [{"role": "assistant", "content": "오늘 마크 야생 시작했어요"}]

            def complete(self, prompt, system=""):
                return "마크 야생 시작함"
        eng._summarize(FakeBrain(), mem)
        again = Memory(cfg.data_dir)
        self.assertEqual(again.summaries[-1]["text"], "마크 야생 시작함")
        self.assertEqual([v["name"] for v in again.viewers.values()], ["철수"])


class ScheduleTests(unittest.TestCase):
    def test_no_second_broadcast_same_day_after_restart(self):
        cfg = AppConfig()
        cfg.data_dir = tempfile.mkdtemp()
        cfg.schedule.days = [0, 1, 2, 3, 4, 5, 6]
        cfg.schedule.start_from, cfg.schedule.start_to = "00:00", "23:59"
        cfg.schedule.rest_day_chance = 0
        (Path(cfg.data_dir) / "last_broadcast.txt").write_text(datetime.now().strftime("%Y-%m-%d"))
        events = []
        eng = Engine(cfg, on_event=lambda k, t: events.append(t))
        th = threading.Thread(target=eng.run_forever, daemon=True)
        th.start()
        time.sleep(0.3)
        eng.stop()
        th.join(5)
        self.assertIsNotNone(eng.next_start_at)
        self.assertGreater(eng.next_start_at.date(), datetime.now().date())

    def test_rest_day_skips_to_next_day(self):
        cfg = AppConfig()
        cfg.schedule.days = [0, 1, 2, 3, 4, 5, 6]
        cfg.schedule.rest_day_chance = 1.0   # 무조건 쉬면 계속 다음 날로 넘어가야 함
        events = []
        eng = Engine(cfg, on_event=lambda k, t: events.append(t))
        cfg.data_dir = tempfile.mkdtemp()
        th = threading.Thread(target=eng.run_forever, daemon=True)
        th.start()
        time.sleep(0.3)
        eng.stop()
        th.join(5)
        rest = [t for t in events if "쉬는 날" in t]
        self.assertGreaterEqual(len(rest), 3)
        self.assertNotEqual(rest[0], rest[1])

    def test_next_start_inside_window(self):
        cfg = ScheduleConfig(days=[0], start_from="19:00", start_to="21:00")
        now = datetime(2026, 12, 15, 12, 0)   # 화요일
        s = next_start(cfg, now, random.Random(1))
        self.assertEqual(s.weekday(), 0)
        self.assertTrue(19 <= s.hour < 21)
        self.assertGreater(s, now)

    def test_end_plan(self):
        cfg = ScheduleConfig(min_minutes=60, max_minutes=120, end_random_minutes=0,
                             end_on_quiet_minutes=10, hard_end_time="")
        start = datetime(2026, 1, 1, 20, 0)
        p = plan_end(cfg, start, random.Random(2))
        self.assertEqual(p.should_end(start + timedelta(minutes=30), start), "")
        self.assertEqual(p.should_end(start + timedelta(minutes=70), start), "채팅이 오래 없음")
        self.assertEqual(p.should_end(start + timedelta(minutes=121), start + timedelta(minutes=120)),
                         "예정 방송 시간")


if __name__ == "__main__":
    unittest.main()
