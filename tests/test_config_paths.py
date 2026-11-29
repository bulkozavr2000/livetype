"""Settings saved by old versions must not send model downloads to the old data folder."""

from __future__ import annotations

import json
from pathlib import Path

from livetype import config


def test_models_dir_saved_as_the_old_default_follows_the_data_folder(monkeypatch, tmp_path):
    data = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "LOCAL_DEFAULT_MODELS", str(tmp_path / "local" / "LiveType" / "models"))
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"models_dir": config.LOCAL_DEFAULT_MODELS, "hotkey": "RightAlt"}), encoding="utf-8")
    cfg = config.Config.load(path)
    assert cfg.models_dir == str(data / "models")
    assert cfg.hotkey == "RightAlt"


def test_a_models_dir_chosen_by_hand_is_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "LOCAL_DEFAULT_MODELS", str(tmp_path / "local" / "LiveType" / "models"))
    path = tmp_path / "config.json"
    mine = str(Path("E:/my models"))
    path.write_text(json.dumps({"models_dir": mine}), encoding="utf-8")
    assert config.Config.load(path).models_dir == mine


def test_old_default_stays_when_it_is_the_data_folder(monkeypatch, tmp_path):
    local = tmp_path / "local" / "LiveType"
    monkeypatch.setattr(config, "DATA_DIR", local)
    monkeypatch.setattr(config, "LOCAL_DEFAULT_MODELS", str(local / "models"))
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"models_dir": str(local / "models")}), encoding="utf-8")
    assert config.Config.load(path).models_dir == str(local / "models")


def test_hand_edited_numbers_of_the_wrong_type_fall_back_to_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"stream_context_ms": None, "asr_threads": "много"}), encoding="utf-8")
    cfg = config.Config.load(path)
    assert (cfg.stream_context_ms, cfg.asr_threads) == (640, 4)
    path.write_text(json.dumps({"stream_context_ms": "320", "asr_threads": -2}), encoding="utf-8")
    cfg = config.Config.load(path)
    assert (cfg.stream_context_ms, cfg.asr_threads) == (320, 4)
    path.write_text(json.dumps({"stream_context_ms": 160, "asr_threads": 2}), encoding="utf-8")
    cfg = config.Config.load(path)
    assert (cfg.stream_context_ms, cfg.asr_threads) == (160, 2)
