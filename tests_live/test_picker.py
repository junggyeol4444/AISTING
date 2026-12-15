import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.chat import ChatMessage
from aisting_live.picker import ChatPicker, PickerSettings


def msg(user, text, t=0.0, donation=0):
    return ChatMessage("test", user, text, donation=donation, received_at=t)


class PickerTests(unittest.TestCase):
    def test_few_chats_all_read_in_order(self):
        p = ChatPicker()
        p.add(msg("a", "안녕하세요", 0))
        p.add(msg("b", "오늘 뭐해요?", 1))
        p.add(msg("c", "반가워요", 2))
        got = []
        while (turn := p.next_turn(now=3)) is not None:
            got.append(turn.focus[0].user)
        self.assertEqual(got, ["a", "b", "c"])

    def test_same_user_consecutive_grouped(self):
        p = ChatPicker()
        p.add(msg("a", "형", 0))
        p.add(msg("a", "오늘 게임 뭐함", 1))
        p.add(msg("b", "ㅎㅇ", 2))
        turn = p.next_turn(now=3)
        self.assertEqual([m.text for m in turn.focus], ["형", "오늘 게임 뭐함"])

    def test_donation_always_first_and_never_dropped(self):
        p = ChatPicker(PickerSettings(busy_threshold=2, visible_window=3, stale_seconds=5))
        for i in range(50):
            p.add(msg(f"u{i}", f"일반 채팅 {i}", 0))
        p.add(msg("donor", "형 화이팅", 0, donation=1000))
        turn = p.next_turn(now=100)
        self.assertEqual(turn.focus[0].user, "donor")

    def test_busy_skips_old_and_picks_from_visible(self):
        p = ChatPicker(PickerSettings(busy_threshold=3, visible_window=5, stale_seconds=10))
        for i in range(30):
            p.add(msg(f"old{i}", f"옛날 채팅 {i}", 0))
        p.add(msg("new1", "ㅋㅋㅋ", 50))
        p.add(msg("new2", "아이스팅 오늘 몇시까지 해?", 51))
        p.add(msg("new3", "ㅎㅇ", 52))
        p.add(msg("new4", "좋아", 52))
        turn = p.next_turn(now=55)
        self.assertEqual(turn.focus[0].user, "new2")
        self.assertGreaterEqual(turn.skipped, 30)

    def test_only_laughs_gives_mood_without_focus(self):
        p = ChatPicker(PickerSettings(busy_threshold=2, visible_window=10))
        for i in range(8):
            p.add(msg(f"u{i}", "ㅋㅋㅋㅋ", 0))
        turn = p.next_turn(now=1)
        self.assertEqual(turn.focus, [])
        self.assertIn("웃음", turn.mood)
        self.assertIsNone(p.next_turn(now=2))

    def test_banned_words_ignored(self):
        p = ChatPicker(PickerSettings(banned_words=("나쁜말",)))
        p.add(msg("x", "이 나쁜말 같은", 0))
        self.assertIsNone(p.next_turn(now=1))


if __name__ == "__main__":
    unittest.main()
