"""StreamEngine with a fake streaming model: text order, live vs inserted at stop, catch-up steps."""

from __future__ import annotations

import threading
import time

import numpy as np

from livetype.config import SAMPLE_RATE, Config
from livetype.stream_engine import PACKET, StreamEngine


class FakeStream:
    """One word per second of audio; flush gives the end of the sentence."""

    def __init__(self, model, ms):
        self.model, self.ms = model, ms
        self.samples = 0
        self.words = 0

    def accept(self, audio):
        self.model.steps.append(len(audio))
        if self.model.slow:
            time.sleep(self.model.slow)
        self.samples += len(audio)
        out = []
        while self.samples >= (self.words + 1) * SAMPLE_RATE:
            self.words += 1
            out.append(("Слово" if self.words == 1 else " слово") + str(self.words))
        return "".join(out)

    def flush(self):
        self.model.flushed = True
        return "."


class FakeModel:
    def __init__(self, slow=0.0):
        self.slow, self.steps, self.flushed, self.contexts = slow, [], False, []

    def stream(self, ms):
        self.contexts.append(ms)
        return FakeStream(self, ms)


def feed_seconds(engine, seconds, block=512):
    x = np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)
    for i in range(0, len(x), block):
        engine.feed(x[i:i + block])
        engine.poll()


def wait_for(cond, timeout=5.0):
    t = time.monotonic() + timeout
    while not cond() and time.monotonic() < t:
        time.sleep(0.01)
    return cond()


def test_live_text_is_typed_in_order_as_it_comes_and_ends_with_the_flush():
    cfg = Config()
    cfg.live_typing, cfg.stream_context_ms = True, 320
    model, typed = FakeModel(), []
    eng = StreamEngine(cfg, None, None, model, on_commit=typed.append)
    feed_seconds(eng, 3.05)
    # one delta may carry several words (a slow step takes all waiting audio at once)
    assert wait_for(lambda: (eng.poll(), "".join(typed).count("слово") >= 2)[1], timeout=20)
    assert "".join(typed) == "Слово1 слово2 слово3"  # typed before stop
    final = eng.finish()
    eng.close()
    assert final == "Слово1 слово2 слово3." and "".join(typed) == final
    assert model.contexts == [320] and model.flushed
    assert all(step % PACKET == 0 for step in model.steps[:-1])  # whole 0.1 s packets; the rest at stop


def test_live_typing_off_types_nothing_until_stop_and_uses_the_most_accurate_mode():
    cfg = Config()
    cfg.live_typing, cfg.stream_context_ms = False, 160
    model, typed = FakeModel(), []
    eng = StreamEngine(cfg, None, None, model, on_commit=typed.append)
    feed_seconds(eng, 2.0)
    time.sleep(0.2)
    eng.poll()
    assert typed == []
    final = eng.finish()
    eng.close()
    assert final == "Слово1 слово2." and typed == []
    assert model.contexts == [640]


def test_a_slow_model_catches_up_in_bigger_steps_without_losing_audio():
    cfg = Config()
    cfg.live_typing = True
    model = FakeModel(slow=0.05)  # 50 ms per step for 100 ms packets fed at once: it falls behind
    eng = StreamEngine(cfg, None, None, model)
    feed_seconds(eng, 3.0, block=PACKET)
    final = eng.finish()
    eng.close()
    assert final == "Слово1 слово2 слово3."
    assert sum(model.steps) == 3 * SAMPLE_RATE
    assert max(model.steps) > PACKET  # some steps took several packets at once


def test_level_is_reported_for_every_block():
    cfg = Config()
    levels = []
    eng = StreamEngine(cfg, None, None, FakeModel(), on_level=levels.append)
    eng.feed(np.full(512, 0.5, dtype=np.float32))
    eng.finish()
    eng.close()
    assert levels == [0.5]


def test_close_without_finish_stops_the_thread():
    eng = StreamEngine(Config(), None, None, FakeModel())
    feed_seconds(eng, 0.5)
    eng.close()
    assert wait_for(lambda: not eng._worker.is_alive())
    assert threading.active_count() >= 1
