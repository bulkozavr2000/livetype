"""App._session with the real engine and model (GigaAM-v4 streaming, StreamEngine), a WAV as the
microphone and a simulated field. No desktop, no real keystrokes: livetype.win's input functions
are replaced by typer_sim.FakeWin."""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import pytest
from typer_sim import FakeUi, FakeUia, FakeWatcher, FakeWin, Field

from livetype import app as app_mod
from livetype import asr, config, win
from livetype.app import App, Typer
from livetype.audio import load_wav
from livetype.textops import one_line, wer
from livetype.uia import Anchor

DATA = Path(__file__).parent / "data"
SPEED = 1.5  # the WAV is played 1.5x faster than real time (the model keeps up by taking bigger steps)


class FastSource:
    """The WAV in 32 ms blocks, SPEED times faster than the microphone would give them."""

    def __init__(self, path: Path):
        self.audio = load_wav(path)
        self.q: queue.Queue = queue.Queue()
        self.finished = threading.Event()
        self._stop = threading.Event()

    def start(self) -> None:
        def run():
            t0 = time.perf_counter()
            for i in range(0, len(self.audio), 512):
                if self._stop.is_set():
                    break
                delay = t0 + i / 16000 / SPEED - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                self.q.put(self.audio[i : i + 512])
            self.finished.set()

        threading.Thread(target=run, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()


@pytest.fixture(scope="module")
def model():
    cfg = config.Config()
    if asr.models_missing(cfg.models_dir, "gigaam-v4"):
        pytest.skip("the GigaAM-v4 model is not downloaded")
    return asr.load(cfg.models_dir, "gigaam-v4")


@pytest.mark.parametrize("use_uia,live,context", [(True, True, 640), (False, True, 320), (True, False, 640)])
def test_real_engine_dictation(model, monkeypatch, tmp_path, use_uia, live, context):
    wav = DATA / "ru_sample.wav"
    if not wav.exists():
        pytest.skip("tests/data/ru_sample.wav is missing")
    cfg = config.Config()
    cfg.use_uia = use_uia
    cfg.live_typing = live
    cfg.stream_context_ms = context
    field = Field("Заметка: ")
    fw = FakeWin(monkeypatch, field)
    typers: list[Typer] = []
    monkeypatch.setattr(win, "InputWatcher", FakeWatcher)
    monkeypatch.setattr(app_mod, "HISTORY_PATH", tmp_path / "history.jsonl")
    orig_init = Typer.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        typers.append(self)

    monkeypatch.setattr(Typer, "__init__", init)
    if use_uia:
        def init_uia(self):
            self.uia = FakeUia(field)
            self.anchor = Anchor(self.uia.field)
            self.mode = "uia"

        monkeypatch.setattr(Typer, "_init_uia", init_uia)
    a = App.__new__(App)
    a.cfg, a.ui = cfg, FakeUi()
    a.source_factory = lambda: FastSource(wav)
    a.auto, a.once, a.debug = True, False, False
    a.cmds, a.phase, a.last = queue.Queue(), "idle", None
    a.text_processor, a.polish_job, a._restart = None, None, False
    a.on_text_settings_changed, a.arm_cancel = (lambda: None), (lambda on: None)
    a.live, a.final, a.vad = None, model, None
    a.hotkey_vk, a.hold_down = 0, False
    a.sounds = app_mod.Sounds(False)

    a._session()

    r, typer = a.last, typers[0]
    ref = (DATA / "ru_sample.txt").read_text(encoding="utf-8").replace("|", " ").strip()
    print(f"\nmode={typer.mode} live={live} context={context} outcome={r.outcome}/{r.detail} "
          f"stop_to_done={r.stop_to_done_s:.2f}s commits={len(r.commit_log)} text={field.text[:120]!r}")
    assert fw.returns == 0 and fw.clipboard == "the user's own clipboard"
    assert r.outcome == "done"
    # typed once, never rewritten: the field ends as the model's text
    assert field.text == "Заметка: " + one_line(r.final_text)
    assert r.final_text == r.live_text
    assert wer(ref, field.text[len("Заметка: "):]) <= 0.08
    if live:
        assert len(r.commit_log) >= 3  # it came in pieces while the audio was still playing
    assert r.stop_to_done_s < 6.0


class _BreaksAfter:
    """The real stream, but recognition fails after `seconds` of audio (e.g. out of memory)."""

    def __init__(self, model, seconds):
        self.model, self.limit = model, int(seconds * 16000)

    def stream(self, ms, *a, **k):
        inner, limit = self.model.stream(ms, *a, **k), self.limit
        seen = [0]

        class S:
            def accept(self, audio):
                seen[0] += len(audio)
                if seen[0] > limit:
                    raise MemoryError("test: recognition failed")
                return inner.accept(audio)

            def flush(self):
                return inner.flush()

        return S()


def test_a_recognition_error_is_reported_not_called_done(model, monkeypatch, tmp_path):
    wav = DATA / "ru_sample.wav"
    if not wav.exists():
        pytest.skip("tests/data/ru_sample.wav is missing")
    cfg = config.Config()
    cfg.use_uia = False
    field = Field("")
    FakeWin(monkeypatch, field)
    monkeypatch.setattr(win, "InputWatcher", FakeWatcher)
    monkeypatch.setattr(app_mod, "HISTORY_PATH", tmp_path / "history.jsonl")
    a = App.__new__(App)
    a.cfg, a.ui = cfg, FakeUi()
    a.source_factory = lambda: FastSource(wav)
    a.auto, a.once, a.debug = True, False, False
    a.cmds, a.phase, a.last = queue.Queue(), "idle", None
    a.text_processor, a.polish_job, a._restart = None, None, False
    a.on_text_settings_changed, a.arm_cancel = (lambda: None), (lambda on: None)
    a.live, a.final, a.vad = None, _BreaksAfter(model, 6), None
    a.hotkey_vk, a.hold_down = 0, False
    a.sounds = app_mod.Sounds(False)

    a._session()

    assert a.last.outcome == "asr_error"
    kinds = [e for e in a.ui.events if e[0] in ("done", "notice")]
    assert kinds and kinds[-1][0] == "notice" and kinds[-1][3] == "error", kinds
    assert not any(e[0] == "done" for e in a.ui.events)
