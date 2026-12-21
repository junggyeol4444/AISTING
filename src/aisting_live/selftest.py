"""자체 점검: EXE가 제대로 만들어졌는지(필요한 부품이 다 들어갔는지) 확인한다.

실행: AISTING_LIVE.exe --selftest   (또는 python -m aisting_live --selftest)
결과는 화면이 없어도 볼 수 있게 aisting_selftest.txt 파일에도 쓴다. 문제가 없으면 종료 코드 0.
"""
from __future__ import annotations

import importlib
import json
import os
import platform
import sys
import tempfile
import traceback

MODULES = [
    "aisting_live.chat", "aisting_live.config", "aisting_live.picker", "aisting_live.brain",
    "aisting_live.memory", "aisting_live.notice", "aisting_live.obs", "aisting_live.scheduler",
    "aisting_live.engine", "aisting_live.gui", "aisting_live.sources", "aisting_live.sources.base",
    "aisting_live.sources.chzzk", "aisting_live.sources.soop", "aisting_live.sources.twitch",
    "aisting_live.sources.youtube", "aisting_live.voice.tts", "aisting_live.voice.player",
    "aisting_live.voice.speaker", "aisting_live.voice.speakable", "aisting_live.voice.training",
]
THIRD_PARTY = ["tkinter", "numpy", "websocket", "obsws_python", "sounddevice"]


def run(result_path: str = "aisting_selftest.txt") -> int:
    lines = [f"AISTING 자체 점검 / Python {platform.python_version()} / {platform.platform()}",
             f"frozen={getattr(sys, 'frozen', False)}"]
    failed = 0

    def check(name, fn):
        nonlocal failed
        try:
            detail = fn()
            lines.append(f"OK   {name}" + (f" ({detail})" if detail else ""))
        except Exception as e:
            failed += 1
            lines.append(f"FAIL {name}: {type(e).__name__}: {e}")
            lines.append("     " + traceback.format_exc().strip().splitlines()[-1])

    for m in MODULES:
        check(f"import {m}", lambda m=m: importlib.import_module(m) and "")
    for m in THIRD_PARTY:
        check(f"import {m}", lambda m=m: getattr(importlib.import_module(m), "__version__", ""))

    def config_roundtrip():
        from aisting_live import config
        d = tempfile.mkdtemp()
        p = os.path.join(d, "c.json")
        c = config.load(p)
        c.persona.name = "점검"
        config.save(c, p)
        with open(p, "rb") as f:
            raw = f.read()
        with open(p, "wb") as f:          # 메모장 등이 붙이는 BOM이 있어도 읽혀야 함
            f.write(b"\xef\xbb\xbf" + raw)
        assert config.load(p).persona.name == "점검"
        return ""

    def picker_and_brain():
        from aisting_live.brain import build_system_prompt, is_banned_output
        from aisting_live.chat import ChatMessage, clean_chat_text
        from aisting_live.config import PersonaConfig
        from aisting_live.picker import ChatPicker
        from aisting_live.voice.speakable import speakable
        p = ChatPicker()
        p.add(ChatMessage("test", "철수", clean_chat_text("ㅎㅇ {:d_1:}"), received_at=0))
        t = p.next_turn(now=1)
        assert t and t.focus[0].user == "철수"
        assert "스트리머" in build_system_prompt(PersonaConfig(), 120)
        assert is_banned_output("씨 발") and not is_banned_output("안녕하세요")
        assert speakable("ㅋㅋㅋ") == "크크크"
        return ""

    def chzzk_parse():
        from aisting_live.sources.chzzk import parse_frame
        frame = json.dumps({"cmd": 93102, "bdy": [{"msg": "화이팅", "msgTypeCode": 10,
                                                   "extras": json.dumps({"payAmount": 1000, "isAnonymous": True})}]})
        m, = parse_frame(frame)
        assert m.is_donation and m.donation == 1000
        return ""

    def audio_devices():
        import sounddevice as sd
        try:
            n = len([d for d in sd.query_devices() if d.get("max_output_channels", 0) > 0])
            return f"출력 장치 {n}개"
        except Exception as e:      # 장치가 없는 PC(서버 등)에서는 목록만 못 읽는 것 — 부품 문제는 아님
            return f"장치 목록 못 읽음: {e}"

    check("설정 파일 읽기/쓰기", config_roundtrip)
    check("채팅 고르기·AI 규칙·음성용 글", picker_and_brain)
    check("치지직 후원 해석", chzzk_parse)
    check("오디오 장치", audio_devices)
    lines.append("결과: " + ("문제 없음" if failed == 0 else f"실패 {failed}개"))
    text = "\n".join(lines) + "\n"
    try:
        with open(result_path, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass
    try:
        print(text)
    except Exception:   # 출력 창의 글자 인코딩이 한글을 못 쓰는 경우 등. 결과는 위 파일에 있음
        pass
    return 0 if failed == 0 else 1
