"""Speed of the speech model on this computer: python scripts/bench.py tests/data/ru_sample.wav"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from livetype import asr  # noqa: E402
from livetype.audio import load_wav  # noqa: E402
from livetype.config import Config  # noqa: E402


def main(path: str) -> None:
    cfg = Config.load()
    x = load_wav(path)
    secs = len(x) / 16000
    model = asr.load(cfg.models_dir, cfg.asr_model, cfg.asr_threads)
    model.text(x[:16000])  # warm-up
    for ms in (160, 320, 640):
        s = model.stream(ms)
        t = time.perf_counter()
        pieces = [s.accept(x[i:i + 1600]) for i in range(0, len(x), 1600)]
        text = "".join(pieces) + s.flush()
        el = time.perf_counter() - t
        print(f"{ms} ms: {el:.2f} s for {secs:.1f} s of audio (real-time factor {el / secs:.2f})")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tests/data/ru_sample.wav")
