"""Download the speech model once (~250 MB); after that LiveType works offline.

The app does this by itself on first start. Models go to <data folder>\\models
(LIVETYPE_HOME > %APPDATA%\\LiveType\\home.txt > %LOCALAPPDATA%\\LiveType).

GigaAM-v4 (ai-sage, MIT): streaming ONNX export with int8 weights.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetype.asr import ensure_models, models_missing  # noqa: E402
from livetype.config import Config  # noqa: E402


def main() -> int:
    cfg = Config.load()
    models, name = cfg.models_dir, cfg.asr_model
    if not models_missing(models, name):
        print(f"{name} already in {models}")
        return 0
    ensure_models(models, name, lambda d, t: print(f"\r{d:6.1f} / {t:.0f} MB", end="", flush=True))
    print(f"\ndone: {models}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
