"""실행: python -m aisting_live            → 실행 화면
       python -m aisting_live --console  → 화면 없이 시험 방송 (키보드로 채팅 입력)
       python -m aisting_live --auto     → 화면 없이 스케줄 자동 모드
"""
from __future__ import annotations

import argparse
import sys
import threading

from . import config as config_mod
from .engine import Engine


def main() -> None:
    ap = argparse.ArgumentParser(prog="aisting_live")
    ap.add_argument("--config", default=str(config_mod.DEFAULT_PATH))
    ap.add_argument("--console", action="store_true", help="화면 없이 시험 방송")
    ap.add_argument("--auto", action="store_true", help="화면 없이 스케줄 자동 모드")
    args = ap.parse_args()
    if not args.console and not args.auto:
        from .gui import main as gui_main
        gui_main(args.config)
        return
    cfg = config_mod.load(args.config)
    eng = Engine(cfg)
    if args.auto:
        try:
            eng.run_forever()
        except KeyboardInterrupt:
            eng.stop()
        return
    th = threading.Thread(target=eng.run_broadcast, kwargs={"use_obs": False, "use_sources": False},
                          daemon=True)
    th.start()
    print("시험 방송 중. '닉네임: 내용' 입력(그냥 내용만 쳐도 됨). '/끝' 마무리, '/지시 내용' 운영자 지시.")
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            if line == "/끝":
                eng.end_broadcast()
                break
            if line.startswith("/지시 "):
                eng.instruct(line[4:])
                continue
            user, _, text = line.partition(":") if ":" in line else ("시청자", "", line)
            eng.inject_chat(user.strip(), text.strip())
    except KeyboardInterrupt:
        eng.stop()
    th.join()


if __name__ == "__main__":
    main()
