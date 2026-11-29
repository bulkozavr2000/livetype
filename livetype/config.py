"""Settings. Stored in %APPDATA%\\LiveType\\config.json (the control panel edits them)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "LiveType"
CONFIG_PATH = CONFIG_DIR / "config.json"
HISTORY_PATH = CONFIG_DIR / "history.jsonl"


def _data_dir() -> Path:
    """Where models, logs and the language-model runtime live (they are big).

    LIVETYPE_HOME env var > the folder written in %APPDATA%\\LiveType\\home.txt > %LOCALAPPDATA%\\LiveType.
    """
    env = os.environ.get("LIVETYPE_HOME")
    if env:
        return Path(env)
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiveType"
    # the pointer may also sit in the default data folder itself (%APPDATA% writes of some
    # packaged apps' child processes are virtualized; %LOCALAPPDATA%\LiveType is seen by all)
    for pointer in (CONFIG_DIR / "home.txt", local / "home.txt"):
        if pointer.is_file():
            text = pointer.read_text(encoding="utf-8-sig").strip()
            if text:
                return Path(text)
    return local


DATA_DIR = _data_dir()
# the data folder when there is no pointer: settings saved by old versions may name its models folder
LOCAL_DEFAULT_MODELS = str(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiveType" / "models")

SAMPLE_RATE = 16_000

# the same presets as Type's «Обработка текста» (gigaEditPrompts)
DEFAULT_RULES = [
    {"id": "remove-fillers", "label": "Без «ну» и «короче»", "enabled": True},
    {"id": "lowercase-start", "label": "С маленькой буквы", "enabled": False},
    {"id": "final-period", "label": "Точка в конце", "enabled": False},
    {"id": "shorter", "label": "Писать коротко", "enabled": False},
]

# settings the control panel may change (everything else is advanced, edit config.json)
PANEL_KEYS = (
    "hotkey", "activation_mode", "microphone", "live_typing", "stream_context_ms", "asr_model",
    "text_processing", "text_model", "text_rules", "show_capsule", "sounds",
)

# version of the settings layout; Config.save writes it, Config.load migrates older files
CONFIG_VERSION = 3

# Config.save writes every field, so an older settings file pins that version's defaults.
# For each version: tuning defaults that changed after it (key -> the default it had).
# On load, a key that still holds its old default gets the new one; values the user set are kept.
OLD_DEFAULTS: dict[int, dict[str, object]] = {
    1: {  # LiveType 0.2.x -> 0.3: final pass on short padded chunks, more sensitive VAD
        "vad_threshold": 0.5,
        "vad_neg_threshold": 0.35,
        "chunk_gap_s": 1.2,
        "chunk_soft_max_s": 22.0,
    },
}


def _int_or(value, default: int, allowed) -> int:
    """A whole number from `allowed`, else `default` (for values edited by hand in config.json)."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return n if n in allowed and not isinstance(value, bool) else default


def migrate(data: dict) -> dict:
    """Settings read from an older file -> settings for this version (a new dict).

    A file without config_version is version 1. Keys whose value equals a default that has
    changed since are dropped, so the new default applies. Everything else is kept as is.
    """
    out = dict(data)
    version = out.get("config_version", 1)
    if not isinstance(version, int) or isinstance(version, bool):
        version = 1
    for v in range(version, CONFIG_VERSION):
        for key, old in OLD_DEFAULTS.get(v, {}).items():
            if key in out and type(out[key]) is not bool and out[key] == old:
                del out[key]
    if version < CONFIG_VERSION:
        out["config_version"] = CONFIG_VERSION
    return out


@dataclass
class Config:
    # --- control panel (same sections as in Type) ---
    hotkey: str = "ctrl+alt+d"  # also single keys like "RightAlt"; Ctrl+Alt+Space is taken on this PC
    activation_mode: str = "toggle"  # "toggle" (Старт-стоп) | "hold" (Удерживать хоткей)
    microphone: str | None = None  # None = system default, else device name
    live_typing: bool = True  # type words while speaking (off: the text is inserted at stop)
    text_processing: bool = False  # extra pass by a local language model (Обработка текста)
    text_model: str = "light"  # "light" (Лёгкая) | "accurate" (Точная)
    text_rules: list = field(default_factory=lambda: [dict(r) for r in DEFAULT_RULES])
    show_capsule: bool = True
    sounds: bool = True

    config_version: int = CONFIG_VERSION

    # --- recognition: GigaAM-v4 streaming (see livetype/gigaam_stream.py) ---
    models_dir: str = str(DATA_DIR / "models")
    asr_model: str = "gigaam-v4"  # "gigaam-v4" (русский и английский) | "gigaam-multilingual-v2" (21 язык)
    stream_context_ms: int = 640  # live typing: how far the model looks ahead, 160 | 320 | 640 ms (640: fewest errors)
    asr_threads: int = 4

    # --- typing ---
    use_uia: bool = True  # find our text in the field via UI Automation (keeps words together)
    after_user_edit: str = "end"  # fields without UI Automation: "end" (Ctrl+End) or "caret"
    user_idle_s: float = 0.8  # wait this long after your own typing/clicks before continuing

    # typer and text processing (0.3)
    rewrite_max_chars: int = 250  # longest tail corrected with Backspace + retyping (no UI Automation)
    undelivered_wait_s: float = 8.0  # at stop, wait this long for the dictation's window to come back
    llm_idle_stop_s: float = 300.0  # stop the language-model server after this long unused

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> Config:
        """Read the settings file and migrate it in memory (the file is written only by save)."""
        cfg = cls()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if isinstance(data, dict):
                cfg.update(migrate(data))
        cfg.stream_context_ms = _int_or(cfg.stream_context_ms, 640, (160, 320, 640))
        cfg.asr_threads = _int_or(cfg.asr_threads, 4, range(1, 65))
        if cfg.models_dir == LOCAL_DEFAULT_MODELS and str(DATA_DIR / "models") != LOCAL_DEFAULT_MODELS:
            # saved by a version from before the data folder moved: the models live in the data folder
            cfg.models_dir = str(DATA_DIR / "models")
        return cfg

    def update(self, data: dict) -> None:
        known = {f.name for f in fields(self)}
        for k, v in data.items():
            if k in known:
                setattr(self, k, v)

    def panel(self) -> dict:
        return {k: getattr(self, k) for k in PANEL_KEYS}

    def save(self, path: Path = CONFIG_PATH) -> None:
        data = asdict(self)
        if data.get("models_dir") == str(DATA_DIR / "models"):
            del data["models_dir"]  # the default follows the data folder if it moves
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")  # write-then-rename: a crash never leaves half a file
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
