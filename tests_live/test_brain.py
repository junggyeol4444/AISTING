import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.brain import Brain, clean_line, split_sentences
from aisting_live.config import BrainConfig, PersonaConfig

PIECES = ["안녕", "하세요! 오늘", "도 방송 왔", "어요. 반가워", "요~ ㅋㅋ"]
SEEN = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append((self.path, body, {k.lower(): v for k, v in self.headers.items()}))
        if not (self.path.endswith("/chat/completions") and "temperature" in body and body["model"] == "no-temp"):
            self.send_response(200)
            self.end_headers()
        if self.path == "/api/chat":
            for p in PIECES:
                self.wfile.write((json.dumps({"message": {"content": p}, "done": False}) + "\n").encode())
            self.wfile.write(b'{"done": true}\n')
        elif self.path.endswith("/chat/completions") and "temperature" in body and body["model"] == "no-temp":
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "Unsupported parameter: temperature"}}')
            return
        elif self.path.endswith("/chat/completions"):
            for p in PIECES:
                self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": p}}]}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        elif self.path == "/v1/messages":
            for p in PIECES:
                self.wfile.write(("data: " + json.dumps({"type": "content_block_delta",
                                                         "delta": {"type": "text_delta", "text": p}}) + "\n\n").encode())
            self.wfile.write(b'data: {"type": "message_stop"}\n\n')


class BrainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _check(self, cfg):
        brain = Brain(cfg, PersonaConfig(name="테스트"))
        out = list(brain.speak("시청자 철수: 안녕"))
        self.assertEqual(out, ["안녕하세요!", "오늘도 방송 왔어요.", "반가워요~ ㅋㅋ"])
        self.assertEqual(len(brain.history), 2)
        return SEEN[-1]

    def test_ollama(self):
        path, body, _ = self._check(BrainConfig(provider="ollama", ollama_url=self.url))
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertEqual(body["options"]["num_ctx"], 8192)

    def test_history_trimmed_by_chars(self):
        b = Brain(BrainConfig(history_max_chars=100), PersonaConfig())
        for i in range(10):
            b._remember("가" * 30, "나" * 30)
        msgs = b._messages("지금")
        from aisting_live.brain import EXAMPLE_TURNS
        hist = msgs[len(EXAMPLE_TURNS) * 2:-1]
        self.assertLessEqual(sum(len(m["content"]) for m in hist), 100)
        self.assertEqual(msgs[-1]["content"], "지금")

    def test_openai(self):
        _, _, headers = self._check(BrainConfig(provider="openai", openai_base_url=self.url + "/v1",
                                                openai_api_key="k"))
        self.assertEqual(headers["authorization"], "Bearer k")

    def test_openai_model_without_temperature(self):
        _, body, _ = self._check(BrainConfig(provider="openai", openai_base_url=self.url + "/v1",
                                             openai_api_key="k", openai_model="no-temp"))
        self.assertNotIn("temperature", body)

    def test_anthropic(self):
        _, body, headers = self._check(BrainConfig(provider="anthropic", anthropic_base_url=self.url,
                                                   anthropic_api_key="k"))
        self.assertIn("테스트", body["system"])
        self.assertEqual(headers["x-api-key"], "k")

    def test_echo_filter(self):
        from aisting_live.brain import is_echo
        self.assertTrue(is_echo("몇 시까지 방송해요?", ["몇시까지 방송해요?"]))
        self.assertTrue(is_echo("ㅎㅇ 하이요 오늘 뭐함?", ["ㅎㅇ", "하이요", "오늘 뭐함?"]))
        self.assertFalse(is_echo("오늘은 열한 시쯤까지 할 것 같아요.", ["몇시까지 방송해요?"]))
        self.assertFalse(is_echo("ㅋㅋ", ["ㅋㅋㅋ"]))

    def test_repeat_and_narration(self):
        from aisting_live.brain import _norm, is_narration
        b = Brain(BrainConfig(), PersonaConfig())
        b.recent_said = [_norm("어서 오세요~"), _norm("오늘은 수다 방송 시작했어요!")]
        self.assertFalse(b._is_repeat("오 철수님 영희님 어서오세요~"))
        self.assertTrue(b._is_repeat("오늘은 수다 방송 시작했어요~"))
        self.assertTrue(is_narration("채팅 창 보면 여기서 노는 사람들 많네요"))
        self.assertTrue(is_narration("좋은 질문이네요!"))
        self.assertFalse(is_narration("오후 3시쯤까지 할 것 같아요"))
        self.assertTrue(is_narration("네 마지막 인사합니다~"))
        self.assertTrue(is_narration("아까 말씀드렸던 것처럼, 이제 끝내야겠어요."))
        self.assertFalse(is_narration("자 오늘은 여기까지 할게요~"))

    def test_foreign_script(self):
        from aisting_live.brain import has_foreign_script
        self.assertTrue(has_foreign_script("어夜 재미있게 보여주셨나 봐요!"))
        self.assertTrue(has_foreign_script("ありがとう"))
        self.assertFalse(has_foreign_script("오늘 재밌었어요 ㅋㅋ OK"))

    def test_banned_output(self):
        from aisting_live.brain import is_banned_output
        self.assertTrue(is_banned_output("아 씨 발 진짜"))
        self.assertTrue(is_banned_output("그건 좀 병.신 같은데"))
        self.assertTrue(is_banned_output("이건 금지단어야", ["금지단어"]))
        self.assertFalse(is_banned_output("여기가 시발점이에요"))
        self.assertFalse(is_banned_output("시바견 귀엽다"))
        self.assertFalse(is_banned_output("오늘 재밌었어요"))

    def test_human_claim(self):
        from aisting_live.brain import claims_human
        self.assertTrue(claims_human("ㅋㅋㅋ 아니 사람 맞아요!"))
        self.assertTrue(claims_human("저 AI 아니에요"))
        self.assertFalse(claims_human("네 AI 맞아요 ㅋㅋ"))
        self.assertFalse(claims_human("사람들 많이 왔네요"))

    def test_split_and_clean(self):
        self.assertEqual(list(split_sentences(iter(["응. 그래서 ", "말이야 진짜?"]))), ["응. 그래서 말이야 진짜?"])
        self.assertEqual(clean_line("*웃음* 아 진짜 😂 웃기네"), "아 진짜 웃기네")


if __name__ == "__main__":
    unittest.main()
