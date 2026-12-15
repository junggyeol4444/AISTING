"""방송 간 기억: 자주 오는 시청자, 지난 방송 요약.

data_dir/memory.json 하나에 저장한다.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

from .chat import ChatMessage


class Memory:
    def __init__(self, data_dir: str | Path, keep_summaries: int = 5):
        self.path = Path(data_dir) / "memory.json"
        self.keep = keep_summaries
        self._lock = threading.Lock()
        self.viewers: dict[str, dict] = {}
        self.summaries: list[dict] = []
        self.notes: list[str] = []          # 운영자가 직접 적어둔 기억
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.viewers = data.get("viewers", {})
                self.summaries = data.get("summaries", [])
                self.notes = data.get("notes", [])
            except Exception:
                pass

    def save(self) -> None:
        with self._lock:
            data = {"viewers": self.viewers, "summaries": self.summaries[-self.keep:],
                    "notes": self.notes}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".mem")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def note_chat(self, msg: ChatMessage, broadcast_id: str) -> None:
        with self._lock:
            v = self.viewers.setdefault(msg.key, {"name": msg.user, "chats": 0,
                                                  "broadcasts": [], "donated": 0})
            v["name"] = msg.user
            v["chats"] += 1
            v["donated"] += msg.donation
            if broadcast_id not in v["broadcasts"]:
                v["broadcasts"] = (v["broadcasts"] + [broadcast_id])[-30:]
            v["last"] = time.strftime("%Y-%m-%d")

    def viewer_hint(self, msg: ChatMessage) -> str:
        with self._lock:
            v = self.viewers.get(msg.key)
        if not v:
            return ""
        n = len(v.get("broadcasts", []))
        if n >= 3:
            return f"{msg.user}님은 {n}번째 방송에 온 단골"
        if n == 2:
            return f"{msg.user}님은 지난 방송에도 왔던 시청자"
        return ""

    def add_summary(self, text: str) -> None:
        if not text.strip():
            return
        with self._lock:
            self.summaries.append({"date": time.strftime("%Y-%m-%d %H:%M"), "text": text.strip()})
            self.summaries = self.summaries[-self.keep:]
        self.save()

    def long_memory_text(self) -> str:
        with self._lock:
            parts = [f"- {s['date']} 방송: {s['text']}" for s in self.summaries[-3:]]
            parts += [f"- {n}" for n in self.notes[-10:]]
            regulars = sorted(self.viewers.values(), key=lambda v: len(v.get("broadcasts", [])),
                              reverse=True)[:10]
        regs = [v["name"] for v in regulars if len(v.get("broadcasts", [])) >= 3]
        if regs:
            parts.append("- 단골 시청자: " + ", ".join(regs))
        return "\n".join(parts)
