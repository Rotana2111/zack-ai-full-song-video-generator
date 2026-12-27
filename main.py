"""Root executable entry point for ZACK AI FULL SONG VIDEO GENERATOR."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure `src/` is importable when running `python main.py` directly
ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from zack_video_gen.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
