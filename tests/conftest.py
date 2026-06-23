# tests/conftest.py — Shared pytest fixtures.
#
# Patches the_notebook.config.BASE_DIR (and derived paths) to a per-test
# temp directory BEFORE the app modules are imported, so tests never touch
# the user's real journal data.

import os
import sys
import importlib

import pytest

# Make the project root importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def tmp_base(tmp_path, monkeypatch):
    """
    Provide a fresh temp directory as BASE_DIR, (re)import the app modules
    against it, and yield a dict of the freshly-imported modules.
    """
    base = tmp_path / "MyJournalApp"
    base.mkdir()

    import the_notebook.config as _config
    monkeypatch.setattr(_config, "BASE_DIR", str(base))
    monkeypatch.setattr(_config, "CONFIG_PATH", str(base / "config.json"))
    monkeypatch.setattr(_config, "META_PATH", str(base / "metadata.json"))
    monkeypatch.setattr(_config, "TEMPLATES_DIR", str(base / ".templates"))
    monkeypatch.setattr(_config, "ATTACHMENTS_DIR", str(base / ".attachments"))
    monkeypatch.setattr(_config, "HISTORY_DIR", str(base / ".history"))
    monkeypatch.setattr(_config, "TRASH_DIR", str(base / ".trash"))
    monkeypatch.setattr(_config, "LOG_PATH", str(base / "app.log"))

    # Reload every app module in dependency order so they pick up the
    # patched config constants.
    import the_notebook.crypto as _crypto
    import the_notebook.models as _models
    importlib.reload(_crypto)
    importlib.reload(_models)

    # Make sure the internal directories exist.
    os.makedirs(_config.TEMPLATES_DIR, exist_ok=True)
    os.makedirs(_config.ATTACHMENTS_DIR, exist_ok=True)
    os.makedirs(_config.HISTORY_DIR, exist_ok=True)
    os.makedirs(_config.TRASH_DIR, exist_ok=True)

    yield {
        "base": str(base),
        "config": _config,
        "crypto": _crypto,
        "models": _models,
    }

    # Reload back to original state.
    importlib.reload(_config)
    importlib.reload(_crypto)
    importlib.reload(_models)


# ── Per-module convenience fixtures ─────────────────────────────────
@pytest.fixture
def config(tmp_base):
    return tmp_base["config"]


@pytest.fixture
def crypto(tmp_base):
    return tmp_base["crypto"]


@pytest.fixture
def models(tmp_base):
    return tmp_base["models"]
