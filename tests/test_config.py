# tests/test_config.py — Unit tests for config.py (no Qt required).

import os
import json

import pytest


# ─────────────────────────────────────────────────────────────────────
# normalize_path
# ─────────────────────────────────────────────────────────────────────

def test_normalize_path_converts_backslashes(config):
    """Windows-style backslashes must become forward slashes so metadata
    keys are portable across operating systems."""
    assert config.normalize_path("foo\\bar\\baz.txt") == "foo/bar/baz.txt"


def test_normalize_path_passes_through_forward_slashes(config):
    assert config.normalize_path("foo/bar/baz.txt") == "foo/bar/baz.txt"


def test_normalize_path_handles_mixed_separators(config):
    assert config.normalize_path("foo\\bar/baz\\qux.txt") == "foo/bar/baz/qux.txt"


# ─────────────────────────────────────────────────────────────────────
# load_config / save_config
# ─────────────────────────────────────────────────────────────────────

def test_load_config_returns_defaults_when_missing(config):
    """With no config.json on disk, load_config must return the defaults."""
    cfg = config.load_config()
    assert cfg["theme"] == "dark"
    assert cfg["salt"] is None
    assert cfg["custom_colors"] == {}
    assert cfg["auto_lock_minutes"] == 15
    assert cfg["auto_theme_dark_start"] == 18
    assert cfg["auto_theme_light_start"] == 6
    assert cfg["minimize_to_tray"] is True


def test_save_then_load_config_roundtrip(config):
    cfg = {"theme": "light", "salt": "abc123", "custom_colors": {"bg": "#fff"},
           "auto_lock_minutes": 5, "auto_theme_dark_start": 20,
           "auto_theme_light_start": 7, "minimize_to_tray": False}
    config.save_config(cfg)
    loaded = config.load_config()
    assert loaded["theme"] == "light"
    assert loaded["salt"] == "abc123"
    assert loaded["custom_colors"] == {"bg": "#fff"}
    assert loaded["auto_lock_minutes"] == 5
    assert loaded["minimize_to_tray"] is False


def test_load_config_handles_corrupt_json(config):
    """A malformed config.json must not crash — it must fall back to defaults."""
    with open(config.CONFIG_PATH, "w") as f:
        f.write("{ this is not valid json")
    cfg = config.load_config()
    assert cfg["theme"] == "dark"
    assert cfg["salt"] is None


def test_validate_config_fills_missing_keys(config):
    """A partial config must be filled in with defaults for missing keys."""
    partial = {"theme": "light"}
    result = config.validate_config(partial)
    assert result["theme"] == "light"
    assert result["salt"] is None
    assert result["custom_colors"] == {}
    assert result["auto_lock_minutes"] == 15
    assert result["minimize_to_tray"] is True


def test_validate_config_repairs_wrong_types(config):
    """Wrong-typed values must be reset to their defaults."""
    bad = {"theme": 123, "custom_colors": "not-a-dict",
           "minimize_to_tray": "yes"}
    result = config.validate_config(bad)
    assert result["theme"] == "dark"  # reset because not a str
    assert result["custom_colors"] == {}  # reset because not a dict
    assert result["minimize_to_tray"] is True  # reset because not a bool


def test_validate_config_keeps_valid_values(config):
    """Correctly-typed values must be preserved."""
    good = {"theme": "custom", "custom_colors": {"accent": "#ff0000"},
            "minimize_to_tray": False}
    result = config.validate_config(good)
    assert result["theme"] == "custom"
    assert result["custom_colors"] == {"accent": "#ff0000"}
    assert result["minimize_to_tray"] is False


# ─────────────────────────────────────────────────────────────────────
# load_metadata / save_metadata
# ─────────────────────────────────────────────────────────────────────

def test_load_metadata_returns_empty_when_missing(config):
    assert config.load_metadata() == {}


def test_save_then_load_metadata_roundtrip(config):
    meta = {
        "Folder/2024-01-01_1.txt": {
            "tags": ["personal", "thoughts"],
            "mood": "😊 Happy",
            "favorite": True,
            "attachments": [{"id": "abc", "name": "photo.jpg"}],
        }
    }
    config.save_metadata(meta)
    loaded = config.load_metadata()
    assert loaded == meta


def test_load_metadata_handles_corrupt_json(config):
    with open(config.META_PATH, "w") as f:
        f.write("not json at all")
    assert config.load_metadata() == {}


# ─────────────────────────────────────────────────────────────────────
# Path constants
# ─────────────────────────────────────────────────────────────────────

def test_path_constants_are_under_base_dir(config, tmp_base):
    """All derived paths must live inside BASE_DIR (no escaping)."""
    base = config.BASE_DIR
    assert config.CONFIG_PATH.startswith(base)
    assert config.META_PATH.startswith(base)
    assert config.TEMPLATES_DIR.startswith(base)
    assert config.ATTACHMENTS_DIR.startswith(base)
    assert config.HISTORY_DIR.startswith(base)
