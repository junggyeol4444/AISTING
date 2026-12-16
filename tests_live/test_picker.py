import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.chat import ChatMessage
from aisting_live.picker import ChatPicker, PickerSettings


def msg(user, text, t=0.0, donation=0):
    return ChatMessage("test", user, text, donation=donation, received_at=t)


class PickerTests(unittest.TestCase):
    def test_quiet_chat_all_seen_in_one_glance(self):
        p = ChatPicker()
        p.add(msg("a", "ㅎㅇ", 0))
        p.add(msg("b", "하이요", 1))
        p.add(msg("c", "오늘 뭐해요?", 2))
        turn = p.next_turn(now=3)
        self.assertEqual([m.user for m in turn.focus], ["a", "b", "c"])
        self.assertEqual([m.user for m in turn.greetings], ["a", "b"])
        self.assertIsNone(p.next_turn(now=4))

    def test_single_laugh_in_quiet_chat_is_just_seen(self):
        p = ChatPicker()
        p.add(msg("a", "ㅋㅋㅋ", 0))
        self.assertIsNone(p.next_turn(now=1))
        self.assertEqual(p.pending(), 0)

    def test_donation_first_and_never_dropped(self):
        p = ChatPicker(PickerSettings(busy_threshold=2, visible_window=3, stale_seconds=5))
        for i in range(50):
            p.add(msg(f"u{i}", f"일반 채팅 {i}", 0))
        p.add(msg("donor", "형 화이팅", 0, donation=1000))
        turn = p.next_turn(now=100)
        self.assertEqual([m.user for m in turn.focus], ["donor"])

    def test_busy_glance_picks_few_and_never_goes_back(self):
        p = ChatPicker(PickerSettings(busy_threshold=3, visible_window=8, stale_seconds=10, max_pick=3))
        for i in range(30):
            p.add(msg(f"old{i}", f"옛날 채팅 {i}", 0))
        p.add(msg("n1", "ㅋㅋㅋ", 50))
        p.add(msg("n2", "아이스팅 오늘 몇시까지 해?", 51))
        p.add(msg("n3", "어제 그 게임 재밌었음", 52))
        p.add(msg("n4", "ㅋㅋㅋㅋ", 52))
        p.add(msg("n5", "배고프다", 53))
        turn = p.next_turn(now=55)
        users = [m.user for m in turn.focus]
        self.assertIn("n2", users)
        self.assertLessEqual(len(set(users)), 3)
        self.assertNotIn("n1", users)
        self.assertIsNone(p.next_turn(now=56))   # 훑은 채팅으로 돌아가지 않음

    def test_recently_answered_user_goes_back(self):
        p = ChatPicker(PickerSettings(busy_threshold=1, max_pick=1))
        p.mark_answered([msg("talker", "", 0)], now=10)
        p.add(msg("talker", "또 질문인데 이건 뭐임?", 11))
        p.add(msg("quiet", "이건 뭐예요?", 11))
        turn = p.next_turn(now=12)
        self.assertEqual(turn.focus[0].user, "quiet")

    def test_flood_of_greetings_only_a_couple(self):
        p = ChatPicker(PickerSettings(busy_threshold=2, max_pick=3, visible_window=20))
        for i in range(10):
            p.add(msg(f"g{i}", "ㅎㅇ", 1))
        p.add(msg("q", "오늘 컨텐츠 뭐예요?", 1))
        turn = p.next_turn(now=2)
        greet = [m for m in turn.focus if m.text == "ㅎㅇ"]
        self.assertLessEqual(len(greet), 2)
        self.assertIn("q", [m.user for m in turn.focus])

    def test_only_laughs_when_busy_gives_mood(self):
        p = ChatPicker(PickerSettings(busy_threshold=2, visible_window=10))
        for i in range(8):
            p.add(msg(f"u{i}", "ㅋㅋㅋㅋ", 0))
        turn = p.next_turn(now=1)
        self.assertEqual(turn.focus, [])
        self.assertIn("웃음", turn.mood)

    def test_emote_only_is_just_a_reaction(self):
        from aisting_live.chat import EMOTE_ONLY
        p = ChatPicker(PickerSettings(busy_threshold=2, visible_window=10))
        for i in range(6):
            p.add(msg(f"u{i}", EMOTE_ONLY, 0))
        p.add(msg("q", "오늘 뭐 먹었어요?", 0))
        turn = p.next_turn(now=1)
        self.assertEqual([m.user for m in turn.focus], ["q"])
        self.assertIn("이모티콘", turn.mood)

    def test_banned_words_ignored(self):
        p = ChatPicker(PickerSettings(banned_words=("나쁜말",)))
        p.add(msg("x", "이 나쁜말 같은", 0))
        self.assertIsNone(p.next_turn(now=1))


if __name__ == "__main__":
    unittest.main()
