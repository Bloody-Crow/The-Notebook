# config.py — Application configuration, metadata, and path constants
# Depends on: i18n (for nothing yet), crypto (for nothing yet)
# Pure Python — no Qt dependencies.

import os
import json


# ─────────────────────────────────────────────
# PATH CONSTANTS
# All file paths in the app derive from BASE_DIR.
# ─────────────────────────────────────────────
BASE_DIR        = os.path.expanduser("~/MyJournalApp")
CONFIG_PATH     = os.path.join(BASE_DIR, "config.json")
META_PATH       = os.path.join(BASE_DIR, "metadata.json")
TEMPLATES_DIR   = os.path.join(BASE_DIR, ".templates")
ATTACHMENTS_DIR = os.path.join(BASE_DIR, ".attachments")
HISTORY_DIR     = os.path.join(BASE_DIR, ".history")


def normalize_path(path: str) -> str:
    """
    Convert any OS path to forward-slash format for metadata keys.
    Ensures backup files are compatible across Windows, macOS, and Linux.
    """
    return path.replace('\\', '/')


def load_config() -> dict:
    """Load config.json, returning defaults if the file doesn't exist."""
    defaults = {"theme": "dark", "salt": None, "custom_colors": {},
                 "auto_lock_minutes": 15, "auto_theme_dark_start": 18,
                 "auto_theme_light_start": 6, "minimize_to_tray": True}
    if not os.path.exists(CONFIG_PATH):
        return defaults
    try:
        with open(CONFIG_PATH, 'r') as f:
            cfg = json.load(f)
        return validate_config(cfg)
    except (json.JSONDecodeError, OSError):
        return defaults


def validate_config(cfg: dict) -> dict:
    """
    Ensure config has the right structure and types.
    Fills in defaults for any missing or malformed keys.
    """
    defaults = {"theme": "dark", "salt": None, "custom_colors": {},
                 "auto_lock_minutes": 15, "auto_theme_dark_start": 18,
                 "auto_theme_light_start": 6, "minimize_to_tray": True}
    for key, default_value in defaults.items():
        if key not in cfg:
            cfg[key] = default_value
    # Theme must be a string
    if not isinstance(cfg.get('theme'), str):
        cfg['theme'] = 'dark'
    # custom_colors must be a dict
    if not isinstance(cfg.get('custom_colors'), dict):
        cfg['custom_colors'] = {}
    # minimize_to_tray must be a bool
    if not isinstance(cfg.get('minimize_to_tray'), bool):
        cfg['minimize_to_tray'] = True
    return cfg


def save_config(cfg: dict):
    """Save config to disk."""
    with open(CONFIG_PATH, 'w') as f:
        json.dump(cfg, f)


def load_metadata() -> dict:
    """Load metadata.json, returning an empty dict if it doesn't exist."""
    if not os.path.exists(META_PATH):
        return {}
    try:
        with open(META_PATH, 'r') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def save_metadata(metadata: dict):
    """Save metadata to disk."""
    with open(META_PATH, 'w') as f:
        json.dump(metadata, f)