import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.sources import chzzk, soop, twitch, youtube


class ParserTests(unittest.TestCase):
    def test_chzzk_chat_and_donation(self):
        chat = json.dumps({"cmd": 93101, "bdy": [{"msg": "안녕", "uid": "u1",
                                                  "profile": json.dumps({"nickname": "철수"})}]})
        don = json.dumps({"cmd": 93102, "bdy": [{"msg": "힘내", "uid": "u2", "msgTypeCode": 10,
                                                 "profile": json.dumps({"nickname": "영희"}),
                                                 "extras": json.dumps({"payAmount": 1000})}]})
        recent = json.dumps({"cmd": 15101, "bdy": {"messageList": [{"msg": "옛날"}]}})
        a, = chzzk.parse_frame(chat)
        b, = chzzk.parse_frame(don)
        self.assertEqual((a.user, a.text, a.donation), ("철수", "안녕", 0))
        self.assertEqual((b.user, b.donation), ("영희", 1000))
        self.assertEqual(chzzk.parse_frame(recent), [])

    def test_soop_chat_and_balloon(self):
        chat = "\x1b\t0005000000" + "00" + "\x0c안녕하세요\x0cuser1(2)\x0c0\x0c1\x0c0\x0c철수\x0c"
        balloon = "\x1b\t0018000000" + "00" + "\x0cbj\x0cuser2\x0c영희\x0c10\x0c0\x0c"
        a, = soop.parse_packets(chat)
        b, = soop.parse_packets(balloon)
        self.assertEqual((a.user, a.text, a.user_id), ("철수", "안녕하세요", "user1"))
        self.assertEqual((b.user, b.donation), ("영희", 10))

    def test_soop_packets_match_previous_working_code(self):
        self.assertEqual(soop._packet("0001", ["", "", "16"]), "\x1b\t000100000600\x0c\x0c\x0c16\x0c")
        self.assertEqual(soop._packet("0000", []), "\x1b\t000000000100\x0c")
        no = "12345"
        old = "\x1b\t0002%06d00\x0c%s\x0c\x0c\x0c\x0c\x0c" % (len(no) + 6, no)
        self.assertEqual(soop._packet("0002", [no, "", "", "", ""]), old)

    def test_twitch(self):
        line = "@bits=100;display-name=Kim;user-id=9 :kim!kim@kim.tmi.twitch.tv PRIVMSG #ch :hello there"
        m = twitch.parse_line(line)
        self.assertEqual((m.user, m.text, m.donation), ("Kim", "hello there", 100))

    def test_youtube(self):
        items = [
            {"snippet": {"type": "textMessageEvent", "textMessageDetails": {"messageText": "하이"}},
             "authorDetails": {"displayName": "A", "channelId": "c1"}},
            {"snippet": {"type": "superChatEvent", "superChatDetails": {
                "amountMicros": "5000000000", "amountDisplayString": "₩5,000", "userComment": "화이팅"}},
             "authorDetails": {"displayName": "B", "channelId": "c2"}},
        ]
        a, b = youtube.parse_items(items)
        self.assertEqual(a.text, "하이")
        self.assertEqual((b.donation, b.text), (5000, "화이팅"))


if __name__ == "__main__":
    unittest.main()
