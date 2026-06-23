# mcp_server.py — Model Context Protocol server for The Notebook.
#
# Exposes journal tools to any MCP-compatible AI client (Claude Desktop,
# OpenClaw, Hermes, Cursor, etc.) via JSON-RPC 2.0 over stdio.
#
# Usage:
#   the-notebook-mcp                          # prompts for password
#   the-notebook-mcp --password MY_PASS       # unlock with password
#   NOTEBOOK_PASS=MY_PASS the-notebook-mcp    # via env var
#
# Tools exposed:
#   - list_folders()                 → list all journal folders
#   - list_entries(folder, date?)    → list entries in a folder
#   - read_entry(path)               → read a specific entry
#   - search_entries(query)          → full-text search
#   - create_entry(folder, content, tags?)  → create a new entry
#   - append_to_entry(path, text)    → append to an existing entry
#   - list_tags()                    → list all tags
#   - get_statistics()               → get journal statistics

import sys
import os
import json
import logging
import argparse
from datetime import datetime

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# MCP SERVER CORE (JSON-RPC 2.0 over stdio)
# ─────────────────────────────────────────────

class MCPServer:
    """Minimal MCP server implementing JSON-RPC 2.0 over stdio."""

    SERVER_INFO = {
        "name": "the-notebook-mcp",
        "version": "1.4.0",
    }

    def __init__(self, password: str = None):
        self.password = password
        self._unlocked = False
        self._tools = self._register_tools()

    def _register_tools(self) -> dict:
        """Return a dict of tool_name → {description, inputSchema, handler}."""
        return {
            "list_folders": {
                "description": "List all journal folders.",
                "inputSchema": {"type": "object", "properties": {}, "required": []},
                "handler": self._tool_list_folders,
            },
            "list_entries": {
                "description": "List entries in a folder, optionally filtered by date (YYYY-MM-DD).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "folder": {"type": "string", "description": "Folder name"},
                        "date": {"type": "string", "description": "Optional date filter (YYYY-MM-DD)"},
                    },
                    "required": ["folder"],
                },
                "handler": self._tool_list_entries,
            },
            "read_entry": {
                "description": "Read the full content of a specific entry.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Entry path (folder/filename.txt)"},
                    },
                    "required": ["path"],
                },
                "handler": self._tool_read_entry,
            },
            "search_entries": {
                "description": "Full-text search across all entries.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search term"},
                    },
                    "required": ["query"],
                },
                "handler": self._tool_search_entries,
            },
            "create_entry": {
                "description": "Create a new journal entry.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "folder": {"type": "string", "description": "Folder name"},
                        "content": {"type": "string", "description": "Entry content (HTML or plain text)"},
                        "tags": {"type": "array", "items": {"type": "string"}, "description": "Optional tags"},
                    },
                    "required": ["folder", "content"],
                },
                "handler": self._tool_create_entry,
            },
            "append_to_entry": {
                "description": "Append text to an existing entry.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Entry path (folder/filename.txt)"},
                        "text": {"type": "string", "description": "Text to append"},
                    },
                    "required": ["path", "text"],
                },
                "handler": self._tool_append_to_entry,
            },
            "list_tags": {
                "description": "List all tags used across the journal.",
                "inputSchema": {"type": "object", "properties": {}, "required": []},
                "handler": self._tool_list_tags,
            },
            "get_statistics": {
                "description": "Get summary statistics about the journal.",
                "inputSchema": {"type": "object", "properties": {}, "required": []},
                "handler": self._tool_get_statistics,
            },
        }

    # ── Tool handlers ──────────────────────────────────────────────

    def _ensure_unlocked(self):
        """Unlock the journal if a password is set."""
        if self._unlocked:
            return
        from .config import load_config
        from .crypto import crypto
        cfg = load_config()
        salt = cfg.get("salt")
        if salt:
            if not self.password:
                raise RuntimeError("Journal is encrypted but no password provided. "
                                   "Use --password or NOTEBOOK_PASS env var.")
            if not crypto.unlock(self.password, salt):
                raise RuntimeError("Failed to unlock journal — wrong password.")
        self._unlocked = True

    def _tool_list_folders(self, **kwargs) -> list:
        self._ensure_unlocked()
        from .models import list_folders
        return list_folders()

    def _tool_list_entries(self, folder: str, date: str = None, **kwargs) -> list:
        self._ensure_unlocked()
        from .models import list_entries
        if date:
            return list_entries(folder, date)
        # If no date, list all .txt files in the folder.
        import os
        from .config import BASE_DIR
        folder_path = os.path.join(BASE_DIR, folder)
        if not os.path.exists(folder_path):
            return []
        return sorted([f for f in os.listdir(folder_path) if f.endswith(".txt")])

    def _tool_read_entry(self, path: str, **kwargs) -> str:
        self._ensure_unlocked()
        import os
        from .config import BASE_DIR
        from .models import read_entry
        full = os.path.join(BASE_DIR, path)
        if not os.path.exists(full):
            raise FileNotFoundError(f"Entry not found: {path}")
        return read_entry(full)

    def _tool_search_entries(self, query: str, **kwargs) -> list:
        self._ensure_unlocked()
        from .models import search_entries, search_index
        results = search_entries(query)
        # If the inverted index is empty/stale, fall back to a direct
        # content scan of all entry files.
        if not results:
            import os
            from .config import BASE_DIR
            from .crypto import decrypt_text
            query_lower = query.lower()
            for root, dirs, files in os.walk(BASE_DIR):
                if any(s in root for s in ['.attachments', '.templates', '.history', '.trash']):
                    continue
                for f in files:
                    if not f.endswith('.txt'):
                        continue
                    try:
                        with open(os.path.join(root, f), 'r', encoding='utf-8') as fh:
                            content = decrypt_text(fh.read())
                        if query_lower in content.lower() or query_lower in f.lower():
                            rel = os.path.relpath(os.path.join(root, f), BASE_DIR).replace('\\', '/')
                            results.append(rel)
                    except Exception:
                        continue
            results = sorted(set(results))
        return results

    def _tool_create_entry(self, folder: str, content: str, tags: list = None, **kwargs) -> str:
        self._ensure_unlocked()
        import os
        from .config import BASE_DIR, normalize_path
        from .models import next_entry_number, write_entry
        from .config import load_metadata, save_metadata
        date_str = datetime.now().strftime("%Y-%m-%d")
        n = next_entry_number(folder, date_str)
        filename = f"{date_str}_{n}.txt"
        full = os.path.join(BASE_DIR, folder, filename)
        write_entry(full, content)
        rel = normalize_path(os.path.join(folder, filename))
        meta = load_metadata()
        meta[rel] = {"tags": tags or [], "mood": "", "favorite": False, "attachments": []}
        save_metadata(meta)
        return rel

    def _tool_append_to_entry(self, path: str, text: str, **kwargs) -> str:
        self._ensure_unlocked()
        import os
        from .config import BASE_DIR
        from .models import read_entry, write_entry, save_history_snapshot
        full = os.path.join(BASE_DIR, path)
        if not os.path.exists(full):
            raise FileNotFoundError(f"Entry not found: {path}")
        save_history_snapshot(full)
        old = read_entry(full)
        new = old + "\n\n" + text
        write_entry(full, new)
        return f"Appended to {path}"

    def _tool_list_tags(self, **kwargs) -> list:
        self._ensure_unlocked()
        from .config import load_metadata
        meta = load_metadata()
        tags = set()
        for m in meta.values():
            tags.update(m.get("tags", []))
        return sorted(tags)

    def _tool_get_statistics(self, **kwargs) -> dict:
        self._ensure_unlocked()
        import os
        from .config import BASE_DIR, load_metadata
        from .crypto import decrypt_text
        meta = load_metadata()
        folders = [d for d in os.listdir(BASE_DIR)
                   if os.path.isdir(os.path.join(BASE_DIR, d)) and not d.startswith(".")]
        entry_count = 0
        word_count = 0
        for root, dirs, files in os.walk(BASE_DIR):
            if any(s in root for s in ['.attachments', '.templates', '.history', '.trash']):
                continue
            for f in files:
                if f.endswith('.txt'):
                    entry_count += 1
                    try:
                        with open(os.path.join(root, f), 'r', encoding='utf-8') as fh:
                            content = decrypt_text(fh.read())
                            word_count += len(content.split())
                    except Exception:
                        pass
        return {
            "folders": len(folders),
            "entries": entry_count,
            "words": word_count,
            "tags": len({t for m in meta.values() for t in m.get("tags", [])}),
            "folder_names": sorted(folders),
        }

    # ── JSON-RPC protocol ──────────────────────────────────────────

    def handle_request(self, request: dict) -> dict | None:
        """Handle a single JSON-RPC request. Returns response dict or None (for notifications)."""
        method = request.get("method")
        params = request.get("params", {})
        req_id = request.get("id")

        # Notifications (no id) don't get a response.
        if req_id is None and method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": self.SERVER_INFO,
                }
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": name,
                            "description": t["description"],
                            "inputSchema": t["inputSchema"],
                        }
                        for name, t in self._tools.items()
                    ]
                }
            elif method == "tools/call":
                tool_name = params.get("name")
                args = params.get("arguments", {})
                tool = self._tools.get(tool_name)
                if not tool:
                    raise ValueError(f"Unknown tool: {tool_name}")
                result = tool["handler"](**args)
                # Wrap result in MCP content format.
                result = {
                    "content": [{
                        "type": "text",
                        "text": json.dumps(result, ensure_ascii=False, default=str),
                    }]
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"}
                }

            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        except Exception as e:
            logger.exception("MCP tool error")
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(e)}
            }

    def run(self):
        """Run the MCP server, reading from stdin and writing to stdout."""
        logger.info("MCP server starting (PID %d)", os.getpid())
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                logger.error("Invalid JSON: %s", line[:200])
                continue

            response = self.handle_request(request)
            if response is not None:
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()

        logger.info("MCP server shutting down")


# ─────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="The Notebook MCP Server")
    parser.add_argument("--password", "-p", help="Journal password (for encrypted journals)")
    args = parser.parse_args()

    password = args.password or os.environ.get("NOTEBOOK_PASS")
    server = MCPServer(password=password)
    server.run()


if __name__ == "__main__":
    main()
