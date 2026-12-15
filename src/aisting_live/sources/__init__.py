"""설정에 들어 있는 플랫폼만 골라 채팅 수신기를 만든다."""
from __future__ import annotations

from ..config import ChatConfig
from .base import ChatSource, OnMessage, OnStatus


def build_sources(cfg: ChatConfig, on_message: OnMessage,
                  on_status: OnStatus | None = None) -> tuple[list[ChatSource], list[str]]:
    sources: list[ChatSource] = []
    errors: list[str] = []

    def add(factory, label):
        try:
            sources.append(factory())
        except Exception as e:
            errors.append(f"{label}: {e}")

    if cfg.chzzk_channel_id:
        from .chzzk import ChzzkSource
        add(lambda: ChzzkSource(cfg.chzzk_channel_id, on_message, on_status), "치지직")
    if cfg.soop_bj_id:
        from .soop import SoopSource
        add(lambda: SoopSource(cfg.soop_bj_id, on_message, on_status), "SOOP")
    if cfg.youtube_channel_id or cfg.youtube_video_id:
        from .youtube import YouTubeSource
        add(lambda: YouTubeSource(cfg.youtube_api_key, cfg.youtube_channel_id,
                                  cfg.youtube_video_id, on_message, on_status), "유튜브")
    if cfg.twitch_channel:
        from .twitch import TwitchSource
        add(lambda: TwitchSource(cfg.twitch_channel, on_message, on_status), "트위치")
    return sources, errors
