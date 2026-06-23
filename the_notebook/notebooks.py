# notebooks.py — Multi-notebook support.
#
# Each "notebook" is a separate directory with its own folders, entries,
# metadata, and optionally its own password. The main config stores a list
# of notebooks and which one is active.

import os
import json
import logging

from .config import BASE_DIR, load_config, save_config

logger = logging.getLogger(__name__)


class NotebookManager:
    """Manages the list of notebooks and switching between them."""

    def __init__(self, config: dict):
        self.config = config

    def list_notebooks(self) -> list[dict]:
        """Return list of notebook dicts: [{name, path, has_password}, ...]."""
        notebooks = self.config.get("notebooks", {})
        result = []
        for name, info in notebooks.items():
            result.append({
                "name": name,
                "path": info.get("path", os.path.join(BASE_DIR, name)),
                "has_password": info.get("salt") is not None,
            })
        if not result:
            # Default notebook.
            result.append({
                "name": "default",
                "path": BASE_DIR,
                "has_password": self.config.get("salt") is not None,
            })
        return result

    def get_active_notebook(self) -> str:
        return self.config.get("active_notebook", "default")

    def create_notebook(self, name: str, path: str | None = None) -> bool:
        """Create a new notebook directory and register it."""
        if name in self.config.get("notebooks", {}):
            logger.warning("Notebook %s already exists", name)
            return False
        if path is None:
            path = os.path.join(os.path.dirname(BASE_DIR), f"TheNotebook-{name}")
        os.makedirs(path, exist_ok=True)
        for subdir in (".templates", ".attachments", ".history", ".trash"):
            os.makedirs(os.path.join(path, subdir), exist_ok=True)
        if "notebooks" not in self.config:
            self.config["notebooks"] = {}
        self.config["notebooks"][name] = {"path": path, "salt": None}
        save_config(self.config)
        logger.info("Created notebook %s at %s", name, path)
        return True

    def switch_to(self, name: str) -> str | None:
        """
        Switch to a notebook. Returns the new BASE_DIR path, or None on error.
        The caller is responsible for reloading all state after switching.
        """
        notebooks = self.config.get("notebooks", {})
        if name not in notebooks and name != "default":
            logger.error("Notebook %s not found", name)
            return None
        if name == "default":
            new_path = BASE_DIR
        else:
            new_path = notebooks[name].get("path", BASE_DIR)
        self.config["active_notebook"] = name
        save_config(self.config)
        logger.info("Switching to notebook %s (path: %s)", name, new_path)
        return new_path

    def delete_notebook(self, name: str) -> bool:
        """Remove a notebook from the config (does NOT delete files)."""
        if name == "default":
            logger.warning("Cannot delete the default notebook")
            return False
        notebooks = self.config.get("notebooks", {})
        if name not in notebooks:
            return False
        del notebooks[name]
        self.config["notebooks"] = notebooks
        if self.config.get("active_notebook") == name:
            self.config["active_notebook"] = "default"
        save_config(self.config)
        return True
