# config.py — Application configuration, metadata, and path constants
# Pure Python — no Qt dependencies.
#
# Phase 1 improvements:
# - XDG-compliant paths on Linux (~/.local/share/TheNotebook/)
# - Config version + migration system
# - Multi-notebook support (NotebookManager in notebooks.py)

import os
import sys
import json
import logging
import shutil

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# CONFIG SCHEMA VERSION
# Bump this when the config schema changes and add a migration in
# _MIGRATIONS below.
# ─────────────────────────────────────────────
CURRENT_CONFIG_VERSION = 2


# ─────────────────────────────────────────────
# PATH CONSTANTS
# On Linux we follow XDG: ~/.local/share/TheNotebook/
# On macOS:    ~/Library/Application Support/TheNotebook/
# On Windows:  %USERPROFILE%\MyJournalApp\ (kept for backward compat)
# ─────────────────────────────────────────────
def _compute_base_dir() -> str:
    """Compute the base data directory, XDG-compliant on Linux."""
    # Backward compatibility: if the old ~/MyJournalApp exists, keep using it.
    legacy = os.path.expanduser("~/MyJournalApp")
    if os.path.exists(legacy):
        return legacy

    if sys.platform == "linux":
        xdg = os.environ.get("XDG_DATA_HOME", "")
        if xdg:
            return os.path.join(xdg, "TheNotebook")
        return os.path.expanduser("~/.local/share/TheNotebook")
    elif sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/TheNotebook")
    else:  # Windows and others
        return legacy  # ~/MyJournalApp


BASE_DIR = _compute_base_dir()
CONFIG_PATH     = os.path.join(BASE_DIR, "config.json")
META_PATH       = os.path.join(BASE_DIR, "metadata.json")
TEMPLATES_DIR   = os.path.join(BASE_DIR, ".templates")
ATTACHMENTS_DIR = os.path.join(BASE_DIR, ".attachments")
HISTORY_DIR     = os.path.join(BASE_DIR, ".history")
TRASH_DIR       = os.path.join(BASE_DIR, ".trash")
LOG_PATH        = os.path.join(BASE_DIR, "app.log")


def normalize_path(path: str) -> str:
    """
    Convert any OS path to forward-slash format for metadata keys.
    Ensures backup files are compatible across Windows, macOS, and Linux.
    """
    return path.replace('\\', '/')


# ─────────────────────────────────────────────
# CONFIG MIGRATION SYSTEM
# ─────────────────────────────────────────────
def _migrate_v0_to_v1(cfg: dict) -> dict:
    """v0 → v1: add config_version field and minimize_to_tray default."""
    if "minimize_to_tray" not in cfg:
        cfg["minimize_to_tray"] = True
    cfg["config_version"] = 1
    logger.info("Migrated config v0 → v1")
    return cfg


def _migrate_v1_to_v2(cfg: dict) -> dict:
    """v1 → v2: add AI settings, notebook settings, encrypted_attachments flag."""
    cfg.setdefault("ai_provider", None)        # 'claude' | 'openai' | 'gemini' | 'ollama' | None
    cfg.setdefault("ai_api_key", None)          # encrypted at rest by caller
    cfg.setdefault("ai_model", None)            # model name override
    cfg.setdefault("ai_base_url", None)         # custom endpoint (Ollama etc.)
    cfg.setdefault("encrypt_attachments", True)
    cfg.setdefault("active_notebook", "default")
    cfg.setdefault("notebooks", {})
    cfg["config_version"] = 2
    logger.info("Migrated config v1 → v2")
    return cfg


_MIGRATIONS = {
    0: _migrate_v0_to_v1,
    1: _migrate_v1_to_v2,
}


def migrate_config(cfg: dict) -> dict:
    """Run all pending migrations on the config dict."""
    version = cfg.get("config_version", 0)
    while version < CURRENT_CONFIG_VERSION:
        migrator = _MIGRATIONS.get(version)
        if migrator is None:
            logger.error("No migration path from config version %d", version)
            break
        cfg = migrator(cfg)
        version = cfg.get("config_version", version)
    return cfg


# ─────────────────────────────────────────────
# CONFIG LOAD / SAVE
# ─────────────────────────────────────────────
_DEFAULTS = {
    "theme": "dark",
    "salt": None,
    "custom_colors": {},
    "auto_lock_minutes": 15,
    "auto_theme_dark_start": 18,
    "auto_theme_light_start": 6,
    "minimize_to_tray": True,
    "config_version": CURRENT_CONFIG_VERSION,
    # v2 additions
    "ai_provider": None,
    "ai_api_key": None,
    "ai_model": None,
    "ai_base_url": None,
    "encrypt_attachments": True,
    "active_notebook": "default",
    "notebooks": {},
}


def load_config() -> dict:
    """Load config.json, returning defaults if the file doesn't exist."""
    if not os.path.exists(CONFIG_PATH):
        return dict(_DEFAULTS)
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        # Run migrations if needed.
        cfg = migrate_config(cfg)
        return validate_config(cfg)
    except (json.JSONDecodeError, OSError):
        return dict(_DEFAULTS)


def validate_config(cfg: dict) -> dict:
    """
    Ensure config has the right structure and types.
    Fills in defaults for any missing or malformed keys.
    """
    for key, default_value in _DEFAULTS.items():
        if key not in cfg:
            cfg[key] = default_value
    # Type checks
    if not isinstance(cfg.get('theme'), str):
        cfg['theme'] = 'dark'
    if not isinstance(cfg.get('custom_colors'), dict):
        cfg['custom_colors'] = {}
    if not isinstance(cfg.get('minimize_to_tray'), bool):
        cfg['minimize_to_tray'] = True
    if not isinstance(cfg.get('notebooks'), dict):
        cfg['notebooks'] = {}
    if not isinstance(cfg.get('encrypt_attachments'), bool):
        cfg['encrypt_attachments'] = True
    # Ensure config_version is set
    cfg.setdefault('config_version', CURRENT_CONFIG_VERSION)
    return cfg


def save_config(cfg: dict):
    """Save config to disk."""
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def load_metadata() -> dict:
    """Load metadata.json, returning an empty dict if it doesn't exist."""
    if not os.path.exists(META_PATH):
        return {}
    try:
        with open(META_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def save_metadata(metadata: dict):
    """Save metadata to disk."""
    os.makedirs(os.path.dirname(META_PATH), exist_ok=True)
    with open(META_PATH, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)


# ─────────────────────────────────────────────
# DIRECTORY INITIALIZATION
# ─────────────────────────────────────────────
def init_directories():
    """Create all required directories if they don't exist."""
    for d in (BASE_DIR, TEMPLATES_DIR, ATTACHMENTS_DIR, HISTORY_DIR, TRASH_DIR):
        os.makedirs(d, exist_ok=True)


# ─────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────
def setup_logging():
    """Configure logging to write to app.log with rotation."""
    import logging.handlers
    os.makedirs(BASE_DIR, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=2_000_000, backupCount=3, encoding='utf-8'
    )
    handler.setFormatter(logging.Formatter(
        '%(asctime)s [%(levelname)s] %(name)s: %(message)s'
    ))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    # Avoid duplicate handlers on re-init.
    if not any(isinstance(h, logging.handlers.RotatingFileHandler)
               for h in root.handlers):
        root.addHandler(handler)
    # Also log warnings+ to stderr for development.
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    console.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    if not any(isinstance(h, logging.StreamHandler) and h.level == logging.WARNING
               for h in root.handlers):
        root.addHandler(console)
