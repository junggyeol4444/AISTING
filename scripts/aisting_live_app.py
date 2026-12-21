"""EXE 빌드용 시작 파일 (PyInstaller가 이 파일을 시작점으로 묶는다)."""
import os
import sys

if getattr(sys, "frozen", False):
    # EXE로 실행: 설정(aisting_live_config.json)과 기록(aisting_live_data)을 EXE 폴더에 둔다
    os.chdir(os.path.dirname(os.path.abspath(sys.executable)))
else:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from aisting_live.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
