import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aisting_live.sources import chzzk, soop, twitch, youtube


class ParserTests(unittest.TestCase):
    def test_chzzk_real_formats(self):
        """2026-12-16 실제 방송에서 받은 형식 그대로(닉네임만 지어낸 것)."""
        def frame(cmd, items):
            return json.dumps({"svcid": "game", "ver": "1", "cmd": cmd, "bdy": items})

        chat = frame(93101, [{"msg": "ㅇㅎ", "msgTypeCode": 1, "uid": "u1",
                              "profile": json.dumps({"nickname": "철수"}), "extras": json.dumps({})}])
        anon = frame(93102, [{"msg": "오늘 휴방인가요?", "msgTypeCode": 10, "profile": None,
                              "extras": json.dumps({"donationType": "CHAT", "payType": "CURRENCY",
                                                    "payAmount": 1000, "isAnonymous": True})}])
        zero = frame(93102, [{"msg": "노래 한 곡 해주세요", "msgTypeCode": 10, "uid": "u2",
                              "profile": json.dumps({"nickname": "영희"}),
                              "extras": json.dumps({"donationType": "CHAT", "payType": "CURRENCY",
                                                    "payAmount": 0, "isAnonymous": False, "nickname": "영희"})}])
        mission = frame(93102, [{"msg": "노래방 깡통", "msgTypeCode": 10, "uid": "u3",
                                 "profile": json.dumps({"nickname": "민수"}),
                                 "extras": json.dumps({"donationType": "MISSION_PARTICIPATION",
                                                       "payAmount": 1000, "isAnonymous": False,
                                                       "nickname": "민수", "missionText": "노래방"})}])
        sub = frame(93102, [{"msg": "34", "msgTypeCode": 11, "uid": "u4",
                             "profile": json.dumps({"nickname": "구독맨"}),
                             "extras": json.dumps({"month": 34, "tierName": "티어1", "tierNo": 1,
                                                   "nickname": "구독맨"})}])
        system = frame(93102, [{"msg": "채팅 참여가 제한되었습니다.", "msgTypeCode": 30,
                                "profile": json.dumps({}), "extras": json.dumps({"styleType": 1})}])
        recent = json.dumps({"cmd": 15101, "bdy": {"messageList": [{"msg": "옛날"}]}})

        a, = chzzk.parse_frame(chat)
        self.assertEqual((a.user, a.text, a.is_donation), ("철수", "ㅇㅎ", False))
        b, = chzzk.parse_frame(anon)
        self.assertEqual((b.user, b.donation, b.donation_label, b.is_donation),
                         ("익명 후원자", 1000, "후원 치즈 1000", True))
        c, = chzzk.parse_frame(zero)
        self.assertEqual((c.user, c.donation, c.donation_label, c.is_donation), ("영희", 0, "후원", True))
        d, = chzzk.parse_frame(mission)
        self.assertEqual((d.user, d.donation_label), ("민수", "미션 후원 치즈 1000"))
        e, = chzzk.parse_frame(sub)
        self.assertEqual((e.user, e.text, e.donation_label, e.is_donation), ("구독맨", "", "구독 34개월", True))
        self.assertEqual(chzzk.parse_frame(system), [])     # 시스템 안내는 채팅이 아님
        self.assertEqual(chzzk.parse_frame(recent), [])

    def test_clean_chat_text(self):
        from aisting_live.chat import EMOTE_ONLY, clean_chat_text
        self.assertEqual(clean_chat_text("{:d_60:}{:d_60:}{:danchoo7:}"), EMOTE_ONLY)
        self.assertEqual(clean_chat_text("ㅋㅋㅋ{:d_76:} 미쳤다"), "ㅋㅋㅋ 미쳤다")
        self.assertEqual(clean_chat_text("여기 봐 https://example.com/abc 대박"), "여기 봐 (링크) 대박")
        self.assertTrue(clean_chat_text("가" * 300).endswith("…"))
        self.assertEqual(clean_chat_text("시간 10:30에 해요"), "시간 10:30에 해요")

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
        items.append({"snippet": {"type": "textMessageEvent",
                                  "textMessageDetails": {"messageText": ":face-blue-smiling::face-blue-smiling:"}},
                      "authorDetails": {"displayName": "C", "channelId": "c3"}})
        a, b, c = youtube.parse_items(items)
        self.assertEqual(a.text, "하이")
        self.assertEqual(c.text, "(이모티콘)")
        self.assertEqual((b.donation, b.text), (5000, "화이팅"))


if __name__ == "__main__":
    unittest.main()
