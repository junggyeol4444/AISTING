"""자막용 글 → 목소리용 글.

AI 답에는 채팅체(ㅋㅋ, ㄹㅇ, ㅇㅇ)가 섞인다. 음성 엔진은 이걸 '키읔키읔'처럼 읽거나
이상한 소리를 내므로, 목소리로 보낼 때만 사람이 실제로 소리 내는 말로 바꾼다.
자막(OBS 텍스트)에는 원래 글을 그대로 쓴다.
"""
from __future__ import annotations

import re

# 자음만으로 된 줄임말 → 소리 내는 말 (긴 것부터 바꾼다)
_ABBR = [
    ("ㄴㅇㅅ", "나이스"), ("ㅇㅋ", "오케이"), ("ㄹㅇ", "리얼"), ("ㅇㅈ", "인정"), ("ㅇㅇ", "응응"),
    ("ㄴㄴ", "노노"), ("ㄱㄱ", "고고"), ("ㅅㄱ", "수고"), ("ㅈㅅ", "죄송"), ("ㄱㅅ", "감사"),
    ("ㄳ", "감사"), ("ㅊㅋ", "축하"), ("ㅎㅇ", "하이"), ("ㅂㅂ", "바이바이"), ("ㅃㅇ", "바이"),
    ("ㄷㄷ", "덜덜"), ("ㅈㄴ", "진짜"), ("ㅁㅊ", "미친"),
]
_LAUGH_K = re.compile(r"ㅋ+")
_LAUGH_H = re.compile(r"ㅎ{2,}")
_CRY = re.compile(r"[ㅠㅜ]+")
_LONE_JAMO = re.compile(r"[ㄱ-ㅎㅏ-ㅣ]+")
_TILDE = re.compile(r"[~∼〜]+")


def speakable(text: str) -> str:
    t = text or ""
    t = _CRY.sub(" ", t)
    for short, spoken in _ABBR:          # 줄임말 먼저 (ㅇㅋ의 ㅋ을 웃음으로 바꾸지 않게)
        t = t.replace(short, spoken)
    t = _LAUGH_K.sub(lambda m: "크" * min(3, max(2, len(m.group()))), t)
    t = _LAUGH_H.sub(lambda m: "흐" * min(3, len(m.group())), t)
    t = _LONE_JAMO.sub(" ", t)          # 남은 자음·모음 조각은 읽지 않음
    t = _TILDE.sub("", t)               # '물결'로 읽히지 않게
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if re.search(r"[0-9A-Za-z가-힣]", t) else ""
