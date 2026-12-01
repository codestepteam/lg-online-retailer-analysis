"""벨기에 추가 회차 실행 입구(2026-11-30). runs/ 대신 runs_belgium/ 아래 회차 폴더를 쓴다. 11월 25개국 회차(runs/2026-11)는 건드리지 않는다.
사용: python pipeline_be.py <단계> --month 2026-11 [인자]   (pdp 모수 자동화 폴더에서, pipeline/run.py와 같은 uv 명령으로)"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "pipeline"))
import common  # noqa: E402
common.RunPaths.__init__.__defaults__ = (HERE / "runs_belgium",)
import run  # noqa: E402
sys.exit(run.main(sys.argv[1:]))
