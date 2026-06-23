# Changelog

All notable changes to The Notebook are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/).

---

## [1.4.0] — 2025-06-22

### 🤖 AI Assistant (NEW)
- **Ask Your Journal** — natural-language Q&A about your past entries.
  The app searches your entries for relevant context and sends them to your
  chosen AI provider.
- **Auto-generated summaries** — weekly or monthly digests of your entries.
- **Sentiment analysis** — analyze the emotional tone of an entry.
- **Auto-tagging suggestions** — AI suggests tags based on entry content.
- Supports four providers (bring your own API key):
  - **Claude (Anthropic)** — `claude-sonnet-4-20250514` and similar
  - **OpenAI (GPT)** — `gpt-4o` and similar
  - **Google Gemini** — `gemini-1.5-pro` and similar
  - **Ollama (local)** — no API key needed, fully private
- API keys are **encrypted at rest** with the same AES-GCM key as entries.
- AI settings dialog accessible via Settings → AI Assistant Settings.

### 🔌 MCP Server (NEW)
- First encrypted journal with **Model Context Protocol** support.
- Exposes 8 tools for AI agents (Claude Desktop, OpenClaw, Hermes, Cursor):
  - Read: `list_folders`, `list_entries`, `read_entry`, `search_entries`,
    `list_tags`, `get_statistics`
  - Write: `create_entry`, `append_to_entry`
- Password-gated — the journal must be unlocked for tools to work.
- Runs as a standalone process: `the-notebook-mcp --password YOUR_PASS`
- Falls back to direct content scan if the search index is empty.

### 🔒 Encrypted Attachments (NEW)
- File attachments are now encrypted with AES-256-GCM.
- Uses a self-describing blob format (`NBENC1` magic + nonce + ciphertext + HMAC).
- Backward compatible — old plaintext attachments still open.
- Toggleable via `encrypt_attachments` config setting.
- Decrypted to a temp file on open (temp file is not cleaned up automatically;
  the OS handles temp cleanup).

### 📓 Multiple Notebooks (NEW)
- Create separate journals (Work, Personal, Dreams, etc.).
- Each notebook has its own directory, password, and folder tree.
- Notebook switcher dialog accessible via Data → Notebooks...
- Switching notebooks requires an app restart (BASE_DIR changes).

### 🏗️ Architecture Improvements
- **PyPI package** — install with `pip install the-notebook`.
- **Package restructure** — flat `.py` files → proper `the_notebook/` package.
- **Console scripts** — `the-notebook` (app) and `the-notebook-mcp` (MCP server).
- **XDG-compliant paths** on Linux (`~/.local/share/TheNotebook/`).
  Backward compatible: existing `~/MyJournalApp/` continues to be used.
- **Config migration system** — `config_version` field + migration runner.
  Automatically upgrades config schema between versions.
- **Threading utilities** — `Worker` class for background operations.
- **Proper logging** — `app.log` with rotation (2MB, 3 backups).
- **`pyproject.toml`** — modern build config with optional extras:
  `ai`, `mcp`, `audio`, `keyring`, `spellcheck`, `all`, `dev`.

### 🔧 Bug Fixes (from v1.1.0)
- All v1.1.0 bug fixes are included.

---

## [1.1.0] — 2025-06-22

### Bug Fixes
- **CRITICAL**: Fixed partial-reencrypt data loss in `set_password`/
  `remove_password`. If re-encryption raised partway through, the code now
  commits the new key state instead of bailing out (which would have left
  files encrypted with a key the app no longer knows about).
- Fixed `eventFilter` crash on shutdown (accessed deleted QTimer).
- Fixed `toggle_minimize_to_tray(False)` stranding the user when the window
  was hidden.
- Fixed `export_all` HTML detection heuristic (`'<' in content` was too broad).
- Fixed `PasswordPromptDialog` lockout timer leak on cancel/Esc.
- Fixed `open_attachment` fragile string parsing (now uses Qt item data).

---

## [1.0.0] — 2025-06-18

### Initial Release
- AES-256-GCM + HMAC-SHA256 encryption
- Bilingual English / Persian-Farsi with RTL + custom Jalali calendar
- Rich-text editor, version history, soft-delete trash, tags/moods/favorites
- Full-text search, command palette, statistics, sync
- System tray, auto-lock, autosave, dark/light/auto/custom themes
- Three-platform binary releases (Windows, macOS Apple Silicon, Linux)
- 60-test pytest suite covering crypto, models, and config
