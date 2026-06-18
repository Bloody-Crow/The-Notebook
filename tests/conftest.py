# tests/conftest.py — Shared pytest fixtures.
#
# The application modules (config, models) read BASE_DIR at import time and
# derive all other paths from it. To keep the test suite hermetic and to
# never touch the user's real ~/MyJournalApp directory, we patch BASE_DIR
# (and the dependent constants) to point at a per-test temp directory
# BEFORE the app modules are imported.

import os
import sys
import importlib

import pytest


@pytest.fixture
def tmp_base(tmp_path, monkeypatch):
    """
    Provide a fresh temp directory as BASE_DIR, (re)import the app modules
    against it, and yield a dict of the freshly-imported modules.

    All app modules are reloaded so their module-level constants
    (BASE_DIR, HISTORY_DIR, etc.) pick up the new tmp_path. This guarantees
    tests can never read or write the user's real journal data.
    """
    base = tmp_path / "MyJournalApp"
    base.mkdir()

    # Make the project root importable.
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

    import config as _config
    monkeypatch.setattr(_config, "BASE_DIR", str(base))
    monkeypatch.setattr(_config, "CONFIG_PATH", str(base / "config.json"))
    monkeypatch.setattr(_config, "META_PATH", str(base / "metadata.json"))
    monkeypatch.setattr(_config, "TEMPLATES_DIR", str(base / ".templates"))
    monkeypatch.setattr(_config, "ATTACHMENTS_DIR", str(base / ".attachments"))
    monkeypatch.setattr(_config, "HISTORY_DIR", str(base / ".history"))

    # Reload every app module in dependency order so they pick up the
    # patched config constants.
    import crypto as _crypto
    import models as _models
    importlib.reload(_crypto)
    importlib.reload(_models)

    # Make sure the internal directories exist for modules that need them.
    os.makedirs(_config.TEMPLATES_DIR, exist_ok=True)
    os.makedirs(_config.ATTACHMENTS_DIR, exist_ok=True)
    os.makedirs(_config.HISTORY_DIR, exist_ok=True)

    yield {
        "base": str(base),
        "config": _config,
        "crypto": _crypto,
        "models": _models,
    }

    # Reload modules back to their original (unpatched) state so later
    # tests get a clean slate.
    importlib.reload(_config)
    importlib.reload(_crypto)
    importlib.reload(_models)


# ── Per-module convenience fixtures ─────────────────────────────────
# Tests that only need a single module can request it directly by name
# (e.g. `def test_x(config, models):`) rather than unpacking tmp_base.

@pytest.fixture
def config(tmp_base):
    return tmp_base["config"]


@pytest.fixture
def crypto(tmp_base):
    return tmp_base["crypto"]


@pytest.fixture
def models(tmp_base):
    return tmp_base["models"]

