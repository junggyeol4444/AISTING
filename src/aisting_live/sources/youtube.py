"""유튜브 라이브 채팅 수신 (YouTube Data API v3, API 키 필요).

- 채널 ID만 넣으면 진행 중인 라이브를 찾아 연결한다(search.list: 할당량 100 소모).
- 할당량을 아끼려면 영상 ID를 직접 넣으면 된다.
- 슈퍼챗(superChatEvent)은 후원으로 처리한다.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urlencode

from ..chat import ChatMessage
from .base import ChatSource, NotLiveYet, http_json

API = "https://www.googleapis.com/youtube/v3/"
# 유튜브 이모지는 본문에 :face-blue-smiling: 같은 글자로 섞여 온다(영문자가 들어간 것만 지움)
_YT_EMOJI = re.compile(r":(?=[^:\s]*[A-Za-z])[A-Za-z0-9_-]{2,60}:")


def parse_items(items: list) -> list[ChatMessage]:
    out = []
    for item in items or []:
        sn = item.get("snippet") or {}
        author = item.get("authorDetails") or {}
        kind = sn.get("type")
        name = author.get("displayName") or "시청자"
        uid = author.get("channelId") or name
        if kind == "textMessageEvent":
            raw = (sn.get("textMessageDetails") or {}).get("messageText") or sn.get("displayMessage", "")
            text = re.sub(r"\s+", " ", _YT_EMOJI.sub(" ", raw)).strip() or ("(이모티콘)" if raw.strip() else "")
            if text:
                out.append(ChatMessage("youtube", name, text, user_id=uid))
        elif kind in ("superChatEvent", "superStickerEvent"):
            d = sn.get("superChatDetails") or sn.get("superStickerDetails") or {}
            micros = int(d.get("amountMicros") or 0)
            out.append(ChatMessage("youtube", name, d.get("userComment") or "",
                                   donation=max(1, micros // 1_000_000),
                                   donation_label=f"슈퍼챗 {d.get('amountDisplayString', '')}".strip(),
                                   user_id=uid))
    return out


class YouTubeSource(ChatSource):
    platform = "youtube"

    def __init__(self, api_key: str, channel_id: str = "", video_id: str = "",
                 on_message=None, on_status=None):
        super().__init__(on_message, on_status)
        if not api_key:
            raise ValueError("유튜브 채팅을 읽으려면 YouTube Data API 키가 필요합니다.")
        if not channel_id and not video_id:
            raise ValueError("유튜브 채널 ID 또는 영상 ID를 넣어주세요.")
        self.api_key, self.channel_id, self.video_id = api_key, channel_id.strip(), video_id.strip()

    def _get(self, path: str, **params) -> dict:
        params["key"] = self.api_key
        return http_json(API + path + "?" + urlencode(params))

    def _find_live_chat_id(self) -> str:
        video_id = self.video_id
        if not video_id:
            found = self._get("search", part="id", channelId=self.channel_id,
                              eventType="live", type="video", maxResults=1)
            items = found.get("items") or []
            if not items:
                # 검색 한 번에 할당량 100 → 자주 하면 하루 할당량이 금방 바닥남. 2분마다만.
                raise NotLiveYet("유튜브 라이브 없음", retry_seconds=120)
            video_id = items[0]["id"]["videoId"]
        info = self._get("videos", part="liveStreamingDetails", id=video_id)
        items = info.get("items") or []
        chat_id = ((items[0].get("liveStreamingDetails") or {}).get("activeLiveChatId")
                   if items else None)
        if not chat_id:
            raise NotLiveYet("유튜브 라이브 채팅 없음", retry_seconds=60)
        return chat_id

    def connect_and_read(self) -> None:
        chat_id = self._find_live_chat_id()
        page_token = None
        first = True
        self.connected = True
        self.status("연결됨")
        while not self.stopped:
            params = {"liveChatId": chat_id, "part": "snippet,authorDetails", "maxResults": 200}
            if page_token:
                params["pageToken"] = page_token
            data = self._get("liveChat/messages", **params)
            page_token = data.get("nextPageToken")
            if not first:   # 연결 전에 지나간 채팅은 읽지 않음
                for msg in parse_items(data.get("items")):
                    self.emit(msg)
            first = False
            # 무료 할당량(하루 10,000)에서 한 번 조회 = 5. 8초 간격이면 3시간 약 6,750.
            wait = max(8.0, min(15.0, (data.get("pollingIntervalMillis") or 5000) / 1000))
            if self._stop_event.wait(wait):
                break
