"""Speech models. GigaAM-v4 (ai-sage, MIT; Russian and English): the official streaming ONNX export
(`model.to_onnx(dir, streaming=True, dynamic_context=True)`), with the encoder's MatMul weights in
8 bits (MatMulNBits, block 32: weight-only, so it keeps the full model's accuracy; plain int8 dynamic
quantization lost 2 points of word errors on noisy audio). The files are attached to the LiveType
GitHub release `MODELS_TAG`, pinned by size and SHA-256 and downloaded once.

More models (e.g. GigaAM Multilingual-v2) fit in MODELS the same way; the panel lists them.
"""

from __future__ import annotations

from pathlib import Path

MODELS_TAG = "models-2026-11"
MODELS_URL = f"https://github.com/bulkozavr2000/livetype/releases/download/{MODELS_TAG}"

# model -> label, files {local name: (size, sha256)}; a release asset is named "<model>__<local name>"
MODELS: dict[str, dict] = {
    "gigaam-v4": {
        "label": "Русский (GigaAM-v4)",
        "files": {
            "rnnt_dynamic_e2e_decoder.onnx": (4599971, "3963faa429c85bf463b53fbc16b892215368d339e426381cb832cf6f08edd88b"),
            "rnnt_dynamic_e2e_joint.onnx": (2712939, "103dc005d1da11c113975f8aa8b0fae664de3da3d06dd983ed3bf16ae9582dc8"),
            "rnnt_dynamic_e2e_tokenizer.model": (14686, "f547bcb38e071694ef1ddb25d9d40c86b4ab88cd0b16ab9fd52f27dd52c48e39"),
            "rnnt_dynamic_stream_frontend.onnx": (3228803, "5245eabc70ce868255bf58630775c0b0f3991d115c11f7b95f84fe3084c0a7f9"),
            "rnnt_dynamic_stream_step.onnx": (269107277, "2e401469a9ad718117d655c591b19b04d2d3a279e553664255db70af31b5b287"),
            "streaming.json": (6681, "ca79de1b456608097fcdb9b595c60f19a39377b60e2f588beaa0b6c7d6537c24"),
        },
    },
}


def download_mb(name: str) -> float:
    return round(sum(size for size, _ in MODELS[name]["files"].values()) / 1e6)


def model_path(models_dir: str | Path, name: str) -> Path:
    return Path(models_dir) / name


def _files(models_dir: str | Path, name: str):
    base = model_path(models_dir, name)
    for f, (size, sha) in MODELS[name]["files"].items():
        yield base / f, f"{MODELS_URL}/{name}__{f}", size, sha


def models_missing(models_dir: str | Path, name: str = "gigaam-v4") -> bool:
    """Missing or wrong-sized files (a quick check on every start; the hash is checked on download)."""
    if name not in MODELS:
        return True
    return any(not p.is_file() or p.stat().st_size != size for p, _, size, _ in _files(models_dir, name))


def ensure_models(models_dir: str | Path, name: str = "gigaam-v4", progress=None) -> None:
    """Download the speech model once. After that everything works offline.

    progress(downloaded_mb, total_mb) is called while downloading.
    """
    from livetype.download import fetch

    todo = [(p, url, size, sha) for p, url, size, sha in _files(models_dir, name)
            if not p.is_file() or p.stat().st_size != size]
    total = sum(size for *_, size, _ in todo) / 1e6
    before = 0
    for p, url, size, sha in todo:
        fetch(url, p, size, sha, (lambda got, b=before: progress((b + got) / 1e6, total)) if progress else None)
        before += size


def repair_models(models_dir: str | Path, name: str = "gigaam-v4", progress=None) -> bool:
    """Called when the model fails to load: re-download every file whose SHA-256 is wrong.

    Returns False if all files were fine (the problem is elsewhere).
    """
    from livetype.download import sha256_of

    bad = [p for p, _, size, sha in _files(models_dir, name)
           if p.is_file() and (p.stat().st_size != size or sha256_of(p) != sha)]
    for p in bad:
        p.unlink(missing_ok=True)
    if not bad and not models_missing(models_dir, name):
        return False
    ensure_models(models_dir, name, progress)
    return True


def load(models_dir: str | Path, name: str = "gigaam-v4", threads: int = 4):
    """The loaded model (livetype.gigaam_stream.GigaAM4)."""
    from livetype.gigaam_stream import GigaAM4

    return GigaAM4(model_path(models_dir, name), threads=threads)


def status(models_dir: str | Path) -> dict:
    """For the panel: every speech model, its label, size and whether it is on disk."""
    return {name: {"label": m["label"], "size_mb": download_mb(name) if m["files"] else 0,
                   "installed": not models_missing(models_dir, name)} for name, m in MODELS.items()}
