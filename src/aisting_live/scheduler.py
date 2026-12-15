"""방송 시작 시각과 종료 조건 계산."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import ScheduleConfig


def _hm(text: str) -> tuple[int, int]:
    h, m = text.strip().split(":")
    return int(h), int(m)


def next_start(cfg: ScheduleConfig, now: datetime | None = None,
               rng: random.Random | None = None) -> datetime | None:
    """다음 방송 시작 시각(허용 요일, 시작 범위 안에서 랜덤). 요일이 비면 None."""
    if not cfg.days:
        return None
    now = now or datetime.now()
    rng = rng or random.Random()
    fh, fm = _hm(cfg.start_from)
    th, tm = _hm(cfg.start_to)
    for add in range(0, 8):
        day = (now + timedelta(days=add)).date()
        if day.weekday() not in cfg.days:
            continue
        lo = datetime.combine(day, datetime.min.time()).replace(hour=fh, minute=fm)
        hi = datetime.combine(day, datetime.min.time()).replace(hour=th, minute=tm)
        if hi < lo:
            hi += timedelta(days=1)
        if hi <= now:
            continue
        lo = max(lo, now)
        return lo + timedelta(seconds=rng.uniform(0, (hi - lo).total_seconds()))
    return None


@dataclass
class EndPlan:
    started: datetime
    min_end: datetime
    planned_end: datetime
    hard_end: datetime | None
    quiet_minutes: int

    def should_end(self, now: datetime, last_chat: datetime) -> str:
        """끝낼 이유가 있으면 이유 문구, 아니면 빈 문자열."""
        if self.hard_end and now >= self.hard_end:
            return "정해둔 마감 시각"
        if now < self.min_end:
            return ""
        if now >= self.planned_end:
            return "예정 방송 시간"
        if self.quiet_minutes and (now - last_chat) >= timedelta(minutes=self.quiet_minutes):
            return "채팅이 오래 없음"
        return ""


def plan_end(cfg: ScheduleConfig, started: datetime | None = None,
             rng: random.Random | None = None) -> EndPlan:
    started = started or datetime.now()
    rng = rng or random.Random()
    base = rng.uniform(cfg.min_minutes, max(cfg.min_minutes, cfg.max_minutes))
    base += rng.uniform(-cfg.end_random_minutes, cfg.end_random_minutes)
    base = max(cfg.min_minutes, base)
    hard = None
    if cfg.hard_end_time:
        h, m = _hm(cfg.hard_end_time)
        hard = started.replace(hour=h, minute=m, second=0, microsecond=0)
        if hard <= started:
            hard += timedelta(days=1)
    return EndPlan(started, started + timedelta(minutes=cfg.min_minutes),
                   started + timedelta(minutes=base), hard, cfg.end_on_quiet_minutes)
