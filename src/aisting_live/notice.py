"""방송 공지 (디스코드 웹훅)."""
from __future__ import annotations

import json
from urllib.request import Request, urlopen


def discord(webhook: str, text: str) -> None:
    if not webhook:
        return
    body = json.dumps({"content": text[:1900]}).encode("utf-8")
    req = Request(webhook, data=body, headers={"Content-Type": "application/json",
                                               "User-Agent": "AISTING-live"})
    with urlopen(req, timeout=10) as r:
        r.read(100)
