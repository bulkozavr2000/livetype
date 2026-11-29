"""GigaAM-v4 streaming recognition with onnxruntime + numpy (no PyTorch).

The model folder is the official streaming ONNX export (`model.to_onnx(dir, streaming=True,
dynamic_context=True)` from ai-sage/GigaAM-v4, MIT), int8-quantized:

  streaming.json                       manifest: files, cache shapes, frame geometry
  <prefix>_stream_frontend.onnx        log-mel frames -> subsampled features (+ caches)
  <prefix>_stream_step.onnx            encoder step (+ attention/convolution caches)
  <prefix>_e2e_decoder.onnx            RNN-T prediction network of the formatted head
  <prefix>_e2e_joint.onnx              RNN-T joint of the formatted head
  <prefix>_e2e_tokenizer.model         SentencePiece vocabulary of the formatted head

This is a port of GigaAMStreaming/_Encoder/RNNTGreedyDecoding from the model's
modeling_gigaam.py: the same feature framing, the same encoder state handling and the same
greedy RNN-T search, so the text is the official streaming text. Text is append-only:
`accept()` returns only words that will never change.

future_context_ms: 160, 320 or 640 (how far the model looks ahead: more = better, later), or
None for full context (the model sees the whole input at once; long inputs need much memory).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
CONTEXTS = (160, 320, 640)
JOINT_WINDOW = 8  # encoder frames scored per joint call (the export supports frame windows)
MAX_SYMBOLS = 10


# ------------------------------------------------------------------ features
def _mel_filters(n_freqs: int, n_mels: int, sr: int, f_min: float, f_max: float) -> np.ndarray:
    """torchaudio.functional.melscale_fbanks(norm=None, mel_scale='htk'): (n_freqs, n_mels)."""
    def hz_to_mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel_to_hz(m):
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)

    all_freqs = np.linspace(0, sr // 2, n_freqs)
    m_pts = np.linspace(hz_to_mel(f_min), hz_to_mel(f_max), n_mels + 2)
    f_pts = mel_to_hz(m_pts)
    f_diff = f_pts[1:] - f_pts[:-1]
    slopes = f_pts[None, :] - all_freqs[:, None]
    down = -slopes[:, :-2] / f_diff[:-1]
    up = slopes[:, 2:] / f_diff[1:]
    return np.maximum(0.0, np.minimum(down, up)).astype(np.float32)


class LogMel:
    """torchaudio MelSpectrogram(center=False, power=2, periodic Hann) + log(clamp(1e-9, 1e9))."""

    def __init__(self, n_fft=320, hop=160, win=320, n_mels=64, f_min=0.0, f_max=8000.0):
        self.n_fft, self.hop, self.win = n_fft, hop, win
        n = np.arange(win)
        window = 0.5 - 0.5 * np.cos(2 * np.pi * n / win)  # torch.hann_window(periodic=True)
        if win < n_fft:  # torch pads the window to n_fft, centred
            left = (n_fft - win) // 2
            window = np.pad(window, (left, n_fft - win - left))
        self.window = window.astype(np.float32)
        self.fb = _mel_filters(n_fft // 2 + 1, n_mels, SAMPLE_RATE, f_min, f_max)

    def frames(self, n_samples: int) -> int:
        return max(0, (n_samples - self.n_fft) // self.hop + 1)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        """Features of every whole frame of `x`: (n_mels, frames), float32."""
        count = self.frames(len(x))
        if not count:
            return np.zeros((self.fb.shape[1], 0), np.float32)
        idx = np.arange(self.n_fft)[None, :] + self.hop * np.arange(count)[:, None]
        spec = np.fft.rfft(x[idx] * self.window, n=self.n_fft, axis=1)
        power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
        mel = power @ self.fb
        return np.log(np.clip(mel, 1e-9, 1e9)).T.astype(np.float32)


# ------------------------------------------------------------------ model
class GigaAM4:
    """The loaded model (shared by all streams; one stream at a time per instance is fine)."""

    def __init__(self, model_dir: str | Path, threads: int = 4):
        import onnxruntime as ort
        import sentencepiece as spm

        d = Path(model_dir)
        self.dir = d
        self.manifest = json.loads((d / "streaming.json").read_text(encoding="utf-8"))
        m = self.manifest
        self.prefix = m["model_name"]
        self.factor = int(m["subsampling_factor"])
        self.frame_ms = float(m["frame_shift_ms"])
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.log_severity_level = 3

        def session(name):
            return ort.InferenceSession(str(d / name), sess_options=so, providers=["CPUExecutionProvider"])

        self.frontend = session(m["frontend"]["file"])
        self.step = session(m["step"]["file"])
        self.decoder = session(f"{self.prefix}_e2e_decoder.onnx")
        self.joint = session(f"{self.prefix}_e2e_joint.onnx")
        self.sp = spm.SentencePieceProcessor()
        self.sp.load(str(d / f"{self.prefix}_e2e_tokenizer.model"))
        self.blank = self.sp.get_piece_size()
        self.mel = LogMel()
        self.front_spec = m["frontend"]["states"]
        self.cache_spec = m["states"]
        self.step_inputs = [i.name for i in self.step.get_inputs()]
        self.front_inputs = [i.name for i in self.frontend.get_inputs()]
        self.dynamic = "context_frames" in self.step_inputs
        lang = next((i for i in self.step.get_inputs() if i.name == "language_vector"), None)
        self.lang_slots = int(lang.shape[-1]) if lang is not None else 0  # multilingual models only
        self.languages = list(m.get("languages", []))  # slot i+1; slot 0 = "auto" (the model decides)
        dec_in = {i.name: i for i in self.decoder.get_inputs()}
        hidden = dec_in["hi"].shape
        self.pred_layers, self.pred_hidden = int(hidden[0]), int(hidden[2])

    def stream(self, future_context_ms: int | None = 640, language: str = "auto") -> Stream:
        return Stream(self, future_context_ms, language)

    def language_vector(self, language: str = "auto") -> np.ndarray | None:
        if not self.lang_slots:
            return None
        v = np.zeros((1, self.lang_slots), np.float32)
        code = (language or "auto").strip().lower()
        v[0, self.languages.index(code) + 1 if code in self.languages else 0] = 1.0
        return v

    def text(self, audio: np.ndarray, future_context_ms: int | None = 640) -> str:
        """Text of a whole recording (streaming mode, one big step)."""
        s = self.stream(future_context_ms)
        return (s.accept(audio) + s.flush()).strip()


def _zeros(spec) -> list[np.ndarray]:
    return [np.zeros(item["shape"], dtype=item["dtype"]) for item in spec]


class Stream:
    """One utterance. Feed audio with accept(); flush() at the end. Both return new text only."""

    def __init__(self, model: GigaAM4, future_context_ms: int | None, language: str = "auto"):
        if future_context_ms is not None and future_context_ms not in CONTEXTS:
            raise ValueError(f"future_context_ms must be one of {CONTEXTS} or None")
        self.m = model
        self.lang = model.language_vector(language)
        self.streaming = future_context_ms is not None
        self.chunk = int((future_context_ms or 640) / model.frame_ms)
        self.size = model.factor * self.chunk if self.streaming else None  # mel frames per step
        self.wave = np.zeros(0, np.float32)
        self.pending = np.zeros((1, model.mel.fb.shape[1], 0), np.float32)
        self.front: list[np.ndarray] | None = None
        self.caches: list[np.ndarray] | None = None
        self.position = 0
        self.valid = 0
        # decoder state
        self.previous: int | None = None
        self.hidden: tuple[np.ndarray, np.ndarray] | None = None
        self.prediction: np.ndarray | None = None
        self.prediction_hidden: tuple[np.ndarray, np.ndarray] | None = None
        self.tokens: list[int] = []
        self.published = ""
        self.finished = False
        self.samples = 0
        self.encoder_s = 0.0

    # ---------------------------------------------------------------- public
    def accept(self, audio: np.ndarray) -> str:
        if self.finished:
            return ""
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        self.samples += len(audio)
        self.wave = np.concatenate([self.wave, audio]) if len(self.wave) else audio.copy()
        self._encode(self._features(), final=False)
        return self._publish(final=False)

    def flush(self) -> str:
        if self.finished:
            return ""
        self._encode(self._features(), final=True)
        text = self._publish(final=True)
        self.finished = True
        return text

    @property
    def text(self) -> str:
        return self.published

    # ---------------------------------------------------------------- internals
    def _features(self) -> np.ndarray:
        mel = self.m.mel
        frames = mel.frames(len(self.wave))
        if not frames:
            return np.zeros((1, mel.fb.shape[1], 0), np.float32)
        count = (frames - 1) * mel.hop + mel.n_fft
        feats = mel(self.wave[:count])
        self.wave = self.wave[frames * mel.hop:].copy()
        return feats[None]

    def _encode(self, mel: np.ndarray, final: bool) -> None:
        m = self.m
        self.pending = np.concatenate([self.pending, mel], axis=2) if mel.shape[2] else self.pending
        total = self.pending.shape[2]
        count = total if final else (total // self.size * self.size if self.size else 0)
        if not count:
            return
        ready, self.pending = self.pending[:, :, :count], self.pending[:, :, count:].copy()
        multiple = self.size or m.factor
        physical = (count + multiple - 1) // multiple * multiple
        if physical > count:
            ready = np.pad(ready, ((0, 0), (0, 0), (0, physical - count)))
        t = time.perf_counter()
        front = self.front if self.front is not None else _zeros(m.front_spec)
        values = [ready.astype(np.float32), np.array([count], np.int64), *front]
        features, valid, *next_front = m.frontend.run(None, dict(zip(m.front_inputs, values)))
        values = [features, valid]
        if m.dynamic:
            values.append(np.array([self.chunk if self.streaming else -1], np.int64))
        values += [np.array([self.position], np.int64), np.array([self.valid], np.int64)]
        if self.lang is not None:
            values.append(self.lang)
        caches = self.caches if self.caches is not None else _zeros(m.cache_spec)
        out = m.step.run(None, dict(zip(m.step_inputs, [*values, *caches])))
        encoded, n_valid, position, cache_valid, *next_caches = out
        self.encoder_s += time.perf_counter() - t
        self.front = [c[0:1].copy() for c in next_front]
        self.caches = [c[0:1].astype(spec["dtype"], copy=True) for c, spec in zip(next_caches, m.cache_spec)]
        self.position, self.valid = int(position[0]), int(cache_valid[0])
        frames = int(n_valid[0])
        if frames:
            self._decode(encoded[0, :, :frames].T)  # (frames, dim)

    def _predict(self) -> None:
        m = self.m
        if self.previous is None:
            label = np.full((1, 1), m.blank, np.int64)
            h = np.zeros((m.pred_layers, 1, m.pred_hidden), np.float32)
            c = np.zeros_like(h)
        else:
            label = np.array([[self.previous]], np.int64)
            h, c = self.hidden
        g, ho, co = m.decoder.run(None, {"x": label, "hi": h, "ci": c})
        self.prediction, self.prediction_hidden = g, (ho, co)

    def _decode(self, x: np.ndarray) -> None:
        """Greedy RNN-T over encoder frames x (T, dim), continuing the stream's decoder state."""
        m = self.m
        T = x.shape[0]
        pos = repeats = 0
        offsets = np.arange(JOINT_WINDOW)
        while pos < T:
            if self.prediction is None:
                self._predict()
            frames = np.minimum(pos + offsets, T - 1)
            enc = x[frames].T[None].astype(np.float32)  # (1, dim, window)
            dec = self.prediction.transpose(0, 2, 1).astype(np.float32)  # (1, hidden, 1)
            logits = m.joint.run(None, {"enc": enc, "dec": dec})[0][0, :, 0, :]
            labels = logits.argmax(-1)
            count = min(JOINT_WINDOW, T - pos)
            hit = next((k for k in range(count) if labels[k] != m.blank), None)
            if hit is None:
                pos += count
                repeats = 0
                continue
            pos += hit
            repeats = 1 if hit else repeats + 1
            token = int(labels[hit])
            self.tokens.append(token)
            self.previous = token
            self.hidden = self.prediction_hidden
            self.prediction = self.prediction_hidden = None
            if repeats >= MAX_SYMBOLS:
                pos += 1
                repeats = 0

    def _publish(self, final: bool) -> str:
        text = self.m.sp.decode(self.tokens)
        if not final:
            text = text.rstrip("�")
        new = text[len(self.published):] if text.startswith(self.published) else text
        self.published = text if text.startswith(self.published) else self.published + new
        return new


