import io
import sys
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.voice.player import decode_wav
from aisting_live.voice.speaker import Speaker
from aisting_live.voice.tts import TTS


def tiny_wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x10" * 1600)
    return buf.getvalue()


class FakeTTS(TTS):
    def synthesize(self, text):
        time.sleep(0.05)
        return tiny_wav()


class FakePlayer:
    def __init__(self):
        self.played = []

    def play(self, wav):
        self.played.append(time.monotonic())
        time.sleep(0.05)

    def stop(self):
        pass


class VoiceTests(unittest.TestCase):
    def test_first_audio_starts_before_ai_finishes(self):
        player = FakePlayer()
        lines_shown = []
        sp = Speaker(FakeTTS(), player, on_line=lines_shown.append)
        finished_at = {}

        def slow_ai():
            yield "첫 문장."
            time.sleep(0.5)        # AI가 다음 문장을 오래 생각함
            yield "두 번째 문장."
            finished_at["t"] = time.monotonic()

        said = sp.say(slow_ai())
        self.assertEqual(said, ["첫 문장.", "두 번째 문장."])
        self.assertEqual(lines_shown, said)
        self.assertLess(player.played[0], finished_at["t"] - 0.3)
        self.assertLess(sp.first_audio_delay, 0.3)

    def test_decode_wav(self):
        audio, rate = decode_wav(tiny_wav())
        self.assertEqual((audio.shape, rate), ((1600, 1), 16000))

    def test_resample_keeps_length_ratio(self):
        import numpy as np
        from aisting_live.voice.player import resample
        a = np.zeros((32000, 1), dtype=np.float32)
        self.assertEqual(resample(a, 32000, 48000).shape, (48000, 1))

    def test_youtube_not_live_waits_long(self):
        from aisting_live.sources.youtube import YouTubeSource
        from aisting_live.sources.base import NotLiveYet
        src = YouTubeSource("key", channel_id="UCx", on_message=lambda m: None)
        src._get = lambda path, **kw: {"items": []}
        with self.assertRaises(NotLiveYet) as cm:
            src._find_live_chat_id()
        self.assertGreaterEqual(cm.exception.retry_seconds, 120)

    def test_ai_error_does_not_crash(self):
        sp = Speaker(FakeTTS(), FakePlayer())

        def broken():
            yield "하나."
            raise RuntimeError("연결 끊김")

        self.assertEqual(sp.say(broken()), ["하나."])
        self.assertTrue(any("연결 끊김" in e for e in sp.errors))


if __name__ == "__main__":
    unittest.main()
