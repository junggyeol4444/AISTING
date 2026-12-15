"""AI 두뇌: 상황을 받아 방송 대사를 만든다.

- provider: ollama(내 PC) / openai(OpenAI 및 호환 서버) / anthropic(Claude)
- 답은 문장 단위로 흘려보낸다(stream) → 첫 문장이 나오자마자 말하기 시작할 수 있음.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Iterator
from urllib.request import Request, urlopen

from .config import BrainConfig, PersonaConfig

SENTENCE_END = re.compile(r"(.+?[.!?~…]+[\"')\]]*)(\s+|$)|(.+?\n)", re.S)


def build_system_prompt(p: PersonaConfig, max_chars: int) -> str:
    names = ", ".join([p.name] + list(p.other_names))
    lines = [
        f"너는 인터넷 생방송을 진행하는 스트리머 '{p.name}'이다. (시청자들이 부르는 이름: {names})",
        f"캐릭터: {p.description}",
        f"말투: {p.speech_style}",
    ]
    if p.background:
        lines.append(f"배경: {p.background}")
    if p.likes:
        lines.append(f"좋아하는 것: {p.likes}")
    if p.dislikes:
        lines.append(f"싫어하는 것: {p.dislikes}")
    lines.append(f"오늘 방송 컨셉: {p.concept}")
    lines += [
        "",
        "[방송 규칙]",
        "- 진짜 사람 스트리머처럼 말한다. 네가 하는 말은 그대로 음성으로 방송에 나간다.",
        f"- 보통 1~2문장, 길어도 {max_chars}자 이내. 설명하듯 길게 말하지 않는다.",
        "- 대화는 이어진다. 앞에서 하던 얘기가 있으면 그 흐름 위에서 채팅을 받아친다.",
        "",
        "[채팅 읽는 법 — 사람 스트리머처럼]",
        "- 채팅창을 훑어보고 눈에 띄는 걸 받아친다. 받은 채팅을 전부 하나씩 답할 필요 없다. 별거 아닌 건 그냥 넘긴다.",
        "- 여러 채팅은 한 흐름으로 묶어서 말한다. 채팅마다 따로따로 답하지 않는다.",
        "- 질문은 짧게 되읽고 답하는 게 자연스럽다. 예: '몇 시까지 하냐고요? 한 열한 시?'",
        "- 닉네임은 가끔만 부른다. 인사, 처음 온 사람, 후원, 단골일 때 정도. 매 채팅마다 'OO님'으로 시작하지 않는다.",
        "- 인사가 여러 개면 한 번에: '오 OO님 OO님 어서오세요~' 정도로 짧게.",
        "- '좋은 질문이네요', '채팅 감사합니다', '반가워요' 같은 판에 박힌 말을 반복하지 않는다.",
        "- 채팅창 상황을 해설하지 않는다. ('다들 웃네', '채팅이 많네', '채팅이 없네' 금지) 그냥 같이 웃거나 하던 얘기를 한다.",
        "- 반응은 감탄사로 빠르게 시작해도 된다: '아 ㅋㅋ', '엥?', '오', '아니'.",
        "- 모르는 사실(일정, 개인 정보, 최신 소식)은 지어내지 말고 얼버무리거나 모르겠다고 한다.",
        "- 후원은 닉네임을 부르며 고맙다고 하고, 후원 메시지가 있으면 거기에 반응한다.",
        "- 이모지, 괄호 속 행동 묘사(*웃음*), 목록, 따옴표로 감싼 대사를 쓰지 않는다.",
        "- AI라는 티를 내지 않는다. '도와드릴게요' 같은 상담원 말투 금지.",
        f"- 다루지 않는 주제: {p.taboo}. 이런 채팅은 가볍게 넘긴다.",
        "- 악플은 무시하거나 가볍게 받아넘기고 싸우지 않는다.",
        "",
        "[예시]",
        "채팅: 철수: ㅎㅇ / 영희: 하이요 / 민수: 오늘 뭐함?",
        "좋음: 오 철수님 영희님 어서오세요~ 오늘이요? 일단 좀 떠들다가 게임 하나 할까 생각 중이에요.",
        "나쁨: 철수님 반가워요! 영희님 반가워요! 민수님 좋은 질문이네요. 오늘은...",
        "채팅: 민수: 목소리 왜케 쉼",
        "좋음: 아 쉬었어요? 어제 좀 많이 떠들었나 봐요 ㅋㅋ",
        "나쁨: 민수님, 걱정해주셔서 감사합니다! 제 목소리가 쉰 이유는 다음과 같습니다.",
        "채팅: (웃음 반응이 많음)",
        "좋음: 아 ㅋㅋㅋ 근데 진짜 그랬다니까요?",
        "나쁨: 다들 웃고 계시네요!",
    ]
    if p.extra_rules:
        lines.append(p.extra_rules)
    return "\n".join(lines)


def split_sentences(stream: Iterator[str], min_chars: int = 6) -> Iterator[str]:
    """글자 조각 스트림을 문장 단위로 묶는다."""
    buf = ""
    for piece in stream:
        buf += piece
        while True:
            m = SENTENCE_END.match(buf)
            if not m:
                break
            sent = (m.group(1) or m.group(3) or "").strip()
            if len(sent) < min_chars and m.end() < len(buf):
                # 너무 짧은 조각("응.")은 다음 문장과 합친다
                nxt = SENTENCE_END.match(buf, m.end())
                if not nxt:
                    break
                sent = (buf[:nxt.end()]).strip()
                buf = buf[nxt.end():]
            else:
                buf = buf[m.end():]
            if sent:
                yield sent
        if len(buf) > 80:   # 문장 부호 없이 길게 이어지면 띄어쓰기에서 끊는다
            cut = buf.rfind(" ", 0, 80)
            if cut > 20:
                yield buf[:cut].strip()
                buf = buf[cut + 1:]
    if buf.strip():
        yield buf.strip()


def clean_line(text: str) -> str:
    text = re.sub(r"\*[^*]{0,30}\*", "", text)            # *행동*
    text = re.sub(r"\([^)]{0,20}(웃음|웃|한숨|박수)[^)]{0,10}\)", "", text)
    text = re.sub(r"[\U0001F300-\U0001FAFF☀-➿]", "", text)  # 이모지
    text = text.replace("**", "").replace("#", "")
    return re.sub(r"\s+", " ", text).strip().strip('"“”')


class Brain:
    def __init__(self, cfg: BrainConfig, persona: PersonaConfig):
        self.cfg = cfg
        self.persona = persona
        self.history: list[dict] = []
        self.long_memory = ""      # 지난 방송 요약 등
        self.facts = ""            # 확실한 방송 정보(지금 시각, 종료 예정, 방송 요일 등)
        self._lock = threading.Lock()

    def system_prompt(self) -> str:
        s = build_system_prompt(self.persona, self.cfg.max_reply_chars)
        if self.facts:
            s += "\n\n[확실한 방송 정보 — 이것만 사실로 말한다]\n" + self.facts
        if self.long_memory:
            s += "\n\n[기억하고 있는 것]\n" + self.long_memory
        return s

    # ---- 공개 함수 ----
    def speak(self, situation: str, cancel: threading.Event | None = None) -> Iterator[str]:
        """상황 설명을 넣으면 말할 문장을 하나씩 돌려준다. 끝나면 대화 기록에 남긴다."""
        messages = self._messages(situation)
        said: list[str] = []
        try:
            for sent in split_sentences(self._stream(messages, cancel)):
                sent = clean_line(sent)
                if not sent:
                    continue
                said.append(sent)
                yield sent
                if cancel is not None and cancel.is_set():
                    break
                if sum(map(len, said)) >= self.cfg.max_reply_chars * 1.5:
                    break
        finally:
            if said:
                self._remember(situation, " ".join(said))

    def complete(self, prompt: str, system: str = "") -> str:
        """기록에 남기지 않는 단발 요청(방송 요약 등)."""
        msgs = [{"role": "user", "content": prompt}]
        return "".join(self._stream(msgs, None, system=system or self.system_prompt(),
                                    max_tokens=600)).strip()

    def check(self) -> str:
        """연결 확인용. 한 줄 답을 받아본다."""
        return self.complete("마이크 테스트. 한 문장으로 짧게 인사해.")

    # ---- 내부 ----
    def _messages(self, situation: str) -> list[dict]:
        with self._lock:
            hist = self.history[-self.cfg.history_turns * 2:]
        return hist + [{"role": "user", "content": situation}]

    def _remember(self, situation: str, reply: str) -> None:
        with self._lock:
            self.history += [{"role": "user", "content": situation},
                             {"role": "assistant", "content": reply}]
            self.history = self.history[-self.cfg.history_turns * 2:]

    def _stream(self, messages, cancel, system: str | None = None,
                max_tokens: int = 300) -> Iterator[str]:
        system = self.system_prompt() if system is None else system
        p = self.cfg.provider
        if p == "ollama":
            yield from self._ollama(messages, system, cancel, max_tokens)
        elif p == "openai":
            yield from self._openai(messages, system, cancel, max_tokens)
        elif p == "anthropic":
            yield from self._anthropic(messages, system, cancel, max_tokens)
        else:
            raise ValueError(f"알 수 없는 AI 종류: {p}")

    @staticmethod
    def _post(url, body, headers, timeout=120):
        h = {"Content-Type": "application/json"}
        h.update(headers)
        return urlopen(Request(url, data=json.dumps(body).encode(), headers=h), timeout=timeout)

    def _ollama(self, messages, system, cancel, max_tokens):
        body = {"model": self.cfg.ollama_model, "stream": True,
                "messages": [{"role": "system", "content": system}] + messages,
                "options": {"temperature": self.cfg.temperature, "num_predict": max_tokens},
                "keep_alive": "30m"}
        with self._post(self.cfg.ollama_url.rstrip("/") + "/api/chat", body, {}) as r:
            for line in r:
                if cancel is not None and cancel.is_set():
                    return
                if not line.strip():
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise RuntimeError("Ollama 오류: " + str(data["error"]))
                piece = (data.get("message") or {}).get("content") or ""
                if piece:
                    yield piece
                if data.get("done"):
                    return

    def _sse(self, response, cancel) -> Iterator[dict]:
        for raw in response:
            if cancel is not None and cancel.is_set():
                return
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            try:
                yield json.loads(payload)
            except ValueError:
                continue

    def _openai(self, messages, system, cancel, max_tokens):
        if not self.cfg.openai_api_key:
            raise RuntimeError("OpenAI API 키가 비어 있습니다.")
        body = {"model": self.cfg.openai_model, "stream": True,
                "temperature": self.cfg.temperature,
                "messages": [{"role": "system", "content": system}] + messages}
        url = self.cfg.openai_base_url.rstrip("/") + "/chat/completions"
        with self._post(url, body, {"Authorization": "Bearer " + self.cfg.openai_api_key}) as r:
            for data in self._sse(r, cancel):
                for choice in data.get("choices") or []:
                    piece = (choice.get("delta") or {}).get("content")
                    if piece:
                        yield piece

    def _anthropic(self, messages, system, cancel, max_tokens):
        if not self.cfg.anthropic_api_key:
            raise RuntimeError("Anthropic API 키가 비어 있습니다.")
        body = {"model": self.cfg.anthropic_model, "max_tokens": max_tokens, "stream": True,
                "temperature": min(1.0, self.cfg.temperature), "system": system,
                "messages": messages}
        headers = {"x-api-key": self.cfg.anthropic_api_key, "anthropic-version": "2023-06-01"}
        with self._post(self.cfg.anthropic_base_url.rstrip("/") + "/v1/messages", body, headers) as r:
            for data in self._sse(r, cancel):
                if data.get("type") == "content_block_delta":
                    piece = (data.get("delta") or {}).get("text")
                    if piece:
                        yield piece
                elif data.get("type") == "error":
                    raise RuntimeError("Anthropic 오류: " + str(data.get("error")))
