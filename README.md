# 📓 The Notebook

[English](README.md) · [فارسی](README.fa.md)

A feature-rich, **encrypted**, **bilingual** (English / Persian-Farsi) personal
journal and diary application for the desktop. Built with Python and PyQt6.

> Your thoughts, your words, your keys.

---

## ✨ Features

### Security
- 🔐 **AES-256-GCM** encryption for every entry, with an additional
  **HMAC-SHA256** integrity tag (defence-in-depth).
- 🔑 **PBKDF2** key derivation (480 000 iterations) with a per-installation
  random salt.
- 🔒 **Auto-lock** after a configurable period of inactivity; keys are
  zeroed from memory on lock.
- 🛡️ **Exponential backoff** on failed unlock attempts (non-blocking).
- 🔗 Optional **OS keyring** integration (macOS Keychain / Windows
  Credential Manager / libsecret) so you don't have to retype your
  password every launch.
- 🔄 **Safe password change** — setting, changing, or removing the password
  re-encrypts every entry *and* every history snapshot in place.

### Writing
- 📝 Rich-text editor with bold / italic / underline / strikethrough,
  bullet and numbered lists.
- 🖼️ **Drag-and-drop images** directly into entries (embedded as base64).
- 🎙️ **Audio notes** — record voice memos inline (optional; requires
  `sounddevice`).
- 📎 **File attachments** of any type.
- 🌐 Three editor views: **WYSIWYG**, **HTML source**, and **Markdown
  preview**.
- 🔄 **Auto-save** every 30 seconds; manual save with `Ctrl+S`.
- 🔤 Optional in-editor **spell check** (requires `pyspellchecker`).

### Organization
- 📁 Folders and dated entries (`YYYY-MM-DD_N.txt`).
- 🏷️ Tags, ⭐ favorites, and 😊 mood tracking.
- 🗑️ **Soft-delete trash** with restore (original path preserved via
  sidecar metadata, so even folder names containing underscores restore
  correctly).
- 📜 **Version history** — every save snapshots the previous version to
  `.history/`, with one-click restore.

### Calendars & search
- 🗓️ Dual calendars: **Gregorian** and a hand-built **Jalali (Persian
  Solar Hijri)** calendar widget, both with entry-count heatmaps.
- 🎉 Holiday / event labels for both Iranian and US calendars.
- 🔍 **Full-text search** via an inverted index (tokenizes English +
  Persian/Arabic script correctly).
- ⌨️ **Command palette** (`Ctrl+Shift+P`) for keyboard-driven access to
  every action.
- 🔎 Quick search bar (`Ctrl+F`).

### Insights & sync
- 📊 **Statistics**: activity graph (last 12 months), tag cloud, per-folder
  breakdown, mood distribution pie chart.
- 💭 **Daily writing prompts** (20 each in English and Persian).
- 📆 **"On This Day"** memories from previous years.
- 🖼️ **Image gallery** across all entries.
- 🔄 **Folder sync** via Markdown (export / import / two-way).
- 💾 **Backup & restore** to/from zip (with safe temp-verify-then-replace).
- 📤 **Batch export** all entries to HTML or Markdown.
- 📥 **Import** a folder of `.md` / `.txt` notes.

### UX
- 🌗 **Dark / Light / Auto (day-night) / Custom color** themes.
- ↪️ Full **RTL layout** when Persian is selected.
- 📌 **System tray** integration with minimize-to-tray (toggleable).
- ⌨️ Extensive keyboard shortcuts.

---

## 🚀 Installation

### Prerequisites
- **Python 3.10 or newer** (tested on 3.10, 3.11, 3.12).
- A graphical desktop (Windows, macOS, or Linux/X11/Wayland).

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/Bloody-Crow/TheNotebook.git
cd TheNotebook

# 2. (Recommended) Create and activate a virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python main.py
```

On first launch you'll be asked to choose a language (English or فارسی),
then optionally set a password. If you set a password, all future entries
are encrypted at rest; if you skip it, entries are stored as plaintext.

### Optional extras

```bash
# OS keychain support (remember password between launches)
pip install keyring

# In-editor spell check
pip install pyspellchecker

# Audio note recording
pip install sounddevice numpy soundfile
```

---

## 📖 Usage

### Creating your first entry
1. Click **+ New Folder** in the left pane and name it (e.g. `Personal`).
2. Pick a date on the calendar.
3. Click **+ New Entry ▾** → **Blank Entry** (or pick a template).
4. Write your entry, add tags/mood if you like, and click **Save Entry**
   (or just press `Ctrl+S` — autosave also runs every 30 seconds).

### Setting / changing / removing the password
- **Security ▸ Set / Change Password** — sets a new password and
  re-encrypts all existing entries (and history) with the new key.
- **Security ▸ Remove Password** — decrypts everything back to plaintext.
  You'll get a warning first, because existing history snapshots that were
  encrypted under the old password can no longer be read without it.

### Keyboard shortcuts
| Shortcut         | Action                |
|------------------|-----------------------|
| `Ctrl+S`         | Save current entry    |
| `Ctrl+F`         | Open search           |
| `Ctrl+Shift+P`   | Command palette       |

### Where is my data stored?
All journal data lives under `~/MyJournalApp/` (or
`%USERPROFILE%\MyJournalApp\` on Windows):

```
~/MyJournalApp/
├── config.json          # app settings (theme, salt, auto-lock, …)
├── metadata.json        # tags, moods, favorites, attachments per entry
├── .search_index.json   # inverted index for full-text search
├── .templates/          # reusable entry templates
├── .attachments/        # attached files (NOT encrypted)
├── .history/            # version snapshots + deleted-folder backups
├── .trash/              # soft-deleted entries (+ sidecar .meta files)
└── <YourFolder>/
    └── 2024-03-15_1.txt # an entry (encrypted if a password is set)
```

> ⚠️ **Back this directory up.** Use **Data ▸ Backup Journal** to produce a
> zip. Note that the zip itself is *not* encrypted — store it on encrypted
> media.

---

## 🔒 Security

See **[SECURITY.md](SECURITY.md)** for the full threat model, cryptographic
design, and what is / isn't encrypted.

**Short version:**
- Entry **text** is encrypted with AES-256-GCM + HMAC-SHA256.
- **Filenames, folder names, tags, moods, favorites, attachments, and the
  search index are NOT encrypted.**
- The app protects against casual inspection of files on disk, not against
  a determined attacker with full disk or memory access.

---

## 🌍 Internationalization

The app ships with full **English** and **Persian (فارسی)** translations,
including:
- A complete string table in `i18n.py`.
- Automatic **RTL layout** when Persian is selected.
- A custom **Jalali calendar** widget (`widgets.PersianCalendarWidget`)
  with correct month lengths and leap-year handling.
- Iranian holiday/event labels (Nowruz, Yalda, etc.) plus Islamic holiday
  names mapped to Farsi.

To add a third language, add a new key to `TRANSLATIONS` in `i18n.py` and
a language button in `LanguageDialog` (`dialogs.py`).

---

## 🏗️ Architecture

The codebase is intentionally split into Qt-free pure-Python modules (fully
unit-testable) and Qt-dependent UI modules:

```
config.py      pure Python   paths, config/metadata JSON I/O
crypto.py      no Qt deps    AES-GCM + HMAC, key derivation, re-encryption
models.py      no Qt deps    entry/folder file I/O, inverted search index
i18n.py        translations + Persian calendar event data
widgets.py     RichTextEditor + PersianCalendarWidget
dialogs.py     all QDialog subclasses
main_window.py JournalApp — the main window
main.py        entry point
tests/         pytest suite for crypto / models / config
```

Dependency direction: `crypto` ← `models` ← `widgets`/`dialogs` ←
`main_window` ← `main`. `crypto` and `models` have no Qt imports and can
be tested headlessly.

---

## 🧪 Development

### Run the test suite

```bash
pip install pytest
pytest tests/ -v
```

The tests cover the pure-Python modules (`crypto.py`, `models.py`,
`config.py`) and use temporary directories so they never touch your real
journal data.

### Project layout conventions
- Pure logic (no `PyQt6` imports) goes in `config.py`, `crypto.py`, or
  `models.py`.
- UI code goes in `widgets.py`, `dialogs.py`, or `main_window.py`.
- Every user-visible string must go through `_tr()` in `i18n.py` — never
  hard-code English in the UI.

---

## 🤝 Contributing

Contributions are welcome! Please:

1. **Open an issue first** to discuss the change (especially for security-
   sensitive or crypto-related work).
2. Fork the repo and create a feature branch.
3. Run `pytest tests/` and make sure it passes.
4. Keep the pure-logic / UI separation described above.
5. Open a pull request with a clear description of what and why.

### Reporting bugs
Use the [GitHub issue tracker](https://github.com/Bloody-Crow/TheNotebook/issues).
Please include:
- OS and Python version.
- Steps to reproduce.
- What you expected vs. what happened.
- (If a crash) the full traceback.

---

## 📜 License

MIT — see [LICENSE](LICENSE).

Copyright © 2025 [Bloody-Crow](https://github.com/Bloody-Crow).

---

## 🙏 Acknowledgements

Built with these excellent open-source projects:
- [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) — Qt bindings
- [cryptography](https://cryptography.io/) — AES-GCM + PBKDF2
- [jdatetime](https://github.com/slashmili/python-jdatetime) — Jalali calendar
- [matplotlib](https://matplotlib.org/) — statistics charts
- [python-holidays](https://github.com/dr-prodigy/python-holidays) — holiday data
- [markdown](https://python-markdown.github.io/) & [markdownify](https://github.com/matthewwithanm/python-markdownify)
