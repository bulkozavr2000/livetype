"""Dictation with GigaAM-v4: the model listens to the stream and its text is typed as it comes.

Live typing on: the microphone audio goes straight into the model's streaming mode (it looks
160, 320 or 640 ms ahead: the panel's mode). Every new piece of text the model settles is typed at
once and never changed afterwards. At stop the model gets the rest of the audio (flush) and the last
words are typed.

Live typing off: the model listens the same way with its most accurate mode (640 ms) and the
text is inserted once, at stop (on 24 test dictations this mode had fewer word errors than
recognizing the whole recording at the end, and stopping is instant).

Recognition runs on a thread of its own, so listening never waits for the model; when it falls
behind it takes the waiting audio in one bigger step (the text does not depend on step sizes).

Contract for the typer (callbacks run on the thread that calls feed/poll/finish, in order):
  on_commit(delta)  `delta` is appended to the end of the text typed so far (engine.text)
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable

import numpy as np

from livetype.config import SAMPLE_RATE, Config

log = logging.getLogger("livetype")

PACKET = SAMPLE_RATE // 10  # the model gets audio in packets of 0.1 s
_FLUSH = object()


class StreamEngine:
    def __init__(
        self,
        cfg: Config,
        live,
        vad,
        final=None,
        on_commit: Callable[[str], None] | None = None,
        on_level: Callable[[float], None] | None = None,
        warm_up: bool = True,
    ):
        self.cfg = cfg
        self.model = final if final is not None else live  # gigaam_stream.GigaAM4
        self.on_commit = on_commit
        self.on_level = on_level
        self.live = bool(cfg.live_typing)
        ms = int(getattr(cfg, "stream_context_ms", 640))
        self.context_ms = (ms if ms in (160, 320, 640) else 640) if self.live else 640
        self._text = ""
        self._rest = np.zeros(0, dtype=np.float32)
        self._samples = 0
        self._in: queue.Queue = queue.Queue()
        self._out: queue.Queue[str] = queue.Queue()
        self._closed = False
        self.error: Exception | None = None
        # diagnostics (no text is logged)
        self.commit_log: list[tuple[float, str]] = []
        self.decode_times: list[float] = []
        self.stop_info: dict = {}
        self._stream = self.model.stream(self.context_ms)
        self._worker = threading.Thread(target=self._run, name="recognize", daemon=True)
        self._worker.start()

    @property
    def audio_time(self) -> float:
        return self._samples / SAMPLE_RATE

    @property
    def text(self) -> str:
        return self._text

    @property
    def live_text(self) -> str:  # name the app and the reports use
        return self._text

    # ---------------------------------------------------------------- input
    def feed(self, samples: np.ndarray) -> None:
        x = samples.astype(np.float32, copy=False).reshape(-1)
        if not len(x):
            return
        if self.on_level:
            self.on_level(float(np.sqrt(np.mean(x * x))))
        self._samples += len(x)
        if len(self._rest):
            x = np.concatenate([self._rest, x])
        n = len(x) // PACKET * PACKET
        if n:
            self._in.put(x[:n].copy())
        self._rest = x[n:].copy()

    def poll(self) -> None:
        """Type the text the model has settled since the last call."""
        while True:
            try:
                delta = self._out.get_nowait()
            except queue.Empty:
                return
            self._deliver(delta)

    def _deliver(self, delta: str) -> None:
        if not delta:
            return
        if not self._text:
            delta = delta.lstrip()
        if not delta:
            return
        self._text += delta
        self.commit_log.append((self.audio_time, delta))
        if self.on_commit and self.live:
            self.on_commit(delta)

    def _take(self) -> tuple[np.ndarray | None, object]:
        """All audio waiting in the queue as one packet (when the model falls behind it then
        catches up in bigger steps; the text does not depend on the packet size), and the
        end marker that came after it, if any."""
        parts: list[np.ndarray] = []
        item = self._in.get()
        while True:
            if item is None or item is _FLUSH:
                return (np.concatenate(parts) if parts else None), item
            parts.append(item)
            try:
                item = self._in.get_nowait()
            except queue.Empty:
                return np.concatenate(parts), ""

    def _run(self) -> None:
        while True:
            audio, end = self._take()
            if end is None:
                return
            try:
                t = time.perf_counter()
                delta = self._stream.accept(audio) if audio is not None else ""
                if end is _FLUSH:
                    delta += self._stream.flush()
                self.decode_times.append(time.perf_counter() - t)
            except Exception as e:  # the dictation goes on; the app reports self.error at stop
                log.exception("streaming recognition failed")
                self.error = e
                delta = ""
            if delta:
                self._out.put(delta)
            if end is _FLUSH:
                return

    # ---------------------------------------------------------------- stop
    def finish(self, budget_s: float | None = None) -> str:
        """Type the rest of the text and return the whole text of the dictation."""
        t0 = time.monotonic()
        if len(self._rest):
            self._in.put(self._rest)
            self._rest = np.zeros(0, dtype=np.float32)
        self._in.put(_FLUSH)
        self._worker.join(120)
        self.poll()
        self.stop_info.update({"stop_s": round(time.monotonic() - t0, 3), "live": self.live,
                               "context_ms": self.context_ms})
        return self._text

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if self._worker.is_alive():
                self._in.put(None)
