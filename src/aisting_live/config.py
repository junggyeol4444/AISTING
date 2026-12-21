"""설정 파일(config.json) 읽기/쓰기.

설정 파일 위치: 실행 폴더의 aisting_live_config.json
(없으면 기본값으로 새로 만든다)
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path

DEFAULT_PATH = Path(os.environ.get("AISTING_LIVE_CONFIG", "aisting_live_config.json"))


@dataclass
class PersonaConfig:
    name: str = "아이스팅"
    other_names: list[str] = field(default_factory=list)   # 시청자가 부르는 별명
    description: str = "친근하고 장난기 있는 한국 남자 버추얼 스트리머"
    speech_style: str = "반말 섞인 편한 말투. 짧게 받아친다."
    likes: str = ""
    dislikes: str = ""
    taboo: str = "정치, 혐오, 실존 인물 비방"
    background: str = ""
    concept: str = "수다 방송"
    extra_rules: str = ""


@dataclass
class ChatConfig:
    chzzk_channel_id: str = ""        # 치지직 채널 ID (32자리)
    soop_bj_id: str = ""              # SOOP 방송자 ID (방송 번호는 자동 조회)
    youtube_api_key: str = ""         # YouTube Data API 키
    youtube_channel_id: str = ""      # UC로 시작하는 채널 ID (진행 중 방송 자동 조회)
    youtube_video_id: str = ""        # 직접 지정할 때만 (비우면 자동)
    twitch_channel: str = ""          # 트위치 채널 이름(영문)
    busy_threshold: int = 6
    visible_window: int = 15
    stale_seconds: float = 25.0
    banned_words: list[str] = field(default_factory=list)


@dataclass
class BrainConfig:
    provider: str = "ollama"          # ollama / openai / anthropic
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_num_ctx: int = 8192        # 문맥 길이(짧으면 캐릭터 설정이 잘려 나감)
    openai_base_url: str = "https://api.openai.com/v1"   # OpenAI 호환 서버면 주소만 바꾸면 됨
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    anthropic_base_url: str = "https://api.anthropic.com"
    max_reply_chars: int = 120
    temperature: float = 0.9
    history_turns: int = 16
    history_max_chars: int = 4000     # 최근 대화 기록 최대 글자 수
    output_banned_words: list[str] = field(default_factory=list)  # 기본 욕설 목록 외에 말하면 안 되는 단어


@dataclass
class VoiceConfig:
    engine: str = "windows"           # windows / gptsovits / none
    windows_voice: str = ""           # 비우면 한국어 음성 자동 선택
    windows_rate: int = 1             # -10 ~ 10
    gptsovits_url: str = "http://127.0.0.1:9880"
    gptsovits_ref_audio: str = ""     # 참조 음성 wav 경로 (3~10초)
    gptsovits_ref_text: str = ""      # 참조 음성에서 말한 내용
    gptsovits_gpt_weights: str = ""   # 학습된 GPT 가중치(.ckpt)
    gptsovits_sovits_weights: str = ""  # 학습된 SoVITS 가중치(.pth)
    gptsovits_dir: str = ""           # GPT-SoVITS 설치 폴더 (학습 도우미용)
    output_device: str = ""           # 비우면 기본 스피커. 예: "CABLE Input"
    volume: float = 1.0


@dataclass
class ObsConfig:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 4455
    password: str = ""
    subtitle_source: str = ""         # 자막을 띄울 OBS 텍스트 소스 이름(선택)
    scene_warmup: str = ""            # 워밍업 때 장면 이름(선택, 비우면 안 바꿈)
    scene_live: str = ""              # 본방송 장면 이름(선택)
    scene_ending: str = ""            # 마무리 장면 이름(선택)


@dataclass
class ScheduleConfig:
    auto_start: bool = False
    days: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])  # 0=월
    start_from: str = "19:00"
    start_to: str = "21:00"           # 이 사이에서 랜덤 시작
    min_minutes: int = 60
    max_minutes: int = 180
    end_random_minutes: int = 20      # 최대 시간에서 ±랜덤
    end_on_quiet_minutes: int = 0     # 0이면 사용 안 함. 채팅이 이 시간 동안 없으면 마무리
    hard_end_time: str = ""           # 예: "02:00" 이 시각 넘으면 마무리
    idle_talk_seconds: int = 40       # 채팅이 이 시간 없으면 혼잣말
    wait_live_seconds: int = 90       # 방송 시작 후 플랫폼 채팅 연결 대기
    warmup_seconds: int = 60          # 켜자마자 떠들지 않고 '세팅 중' 분위기로 있는 시간
    wind_down_minutes: int = 3        # "슬슬 마무리" 예고 후 실제 끝내기까지
    rest_day_chance: float = 0.1      # 방송 요일이어도 가끔 쉬는 확률(0~1)


@dataclass
class NoticeConfig:
    discord_webhook: str = ""
    notice_before_minutes: int = 10
    end_notice: bool = True
    ai_text: bool = True              # 공지 문구를 AI가 매번 다르게 씀


@dataclass
class AppConfig:
    persona: PersonaConfig = field(default_factory=PersonaConfig)
    chat: ChatConfig = field(default_factory=ChatConfig)
    brain: BrainConfig = field(default_factory=BrainConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    obs: ObsConfig = field(default_factory=ObsConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    notice: NoticeConfig = field(default_factory=NoticeConfig)
    data_dir: str = "aisting_live_data"


def _fill(cls, data):
    if not isinstance(data, dict):
        return cls()
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        value = data[f.name]
        default = f.default_factory() if callable(f.default_factory) else f.default  # type: ignore[misc]
        if is_dataclass(default):
            kwargs[f.name] = _fill(type(default), value)
        else:
            kwargs[f.name] = value
    return cls(**kwargs)


def load(path: Path | str = DEFAULT_PATH) -> AppConfig:
    path = Path(path)
    if not path.exists():
        cfg = AppConfig()
        save(cfg, path)
        return cfg
    with open(path, encoding="utf-8-sig") as f:   # 메모장 등이 붙이는 BOM도 읽음
        return _fill(AppConfig, json.load(f))


def save(cfg: AppConfig, path: Path | str = DEFAULT_PATH) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cfg", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(asdict(cfg), f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
