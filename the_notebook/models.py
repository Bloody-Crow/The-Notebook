# models.py — All file I/O for entries and folders.
# No Qt dependencies. Every function takes plain Python types and returns plain Python types.
# This makes it fully testable without launching a UI.

import os
import re
import shutil
import tempfile
import json
import logging
from datetime import datetime

from .config import (BASE_DIR, HISTORY_DIR, TEMPLATES_DIR,
                    normalize_path, load_metadata, save_metadata)
from .crypto import (encrypt_text, decrypt_text, crypto, derive_key,
                    re_encrypt_ciphertext, DECRYPT_FAILED_PLACEHOLDER,
                    INTEGRITY_FAILED_PLACEHOLDER)

logger = logging.getLogger(__name__)

# Names that may never be used as a user folder/entry suffix because they
# would collide with internal app directories or escape BASE_DIR.
_RESERVED_NAMES = {".templates", ".attachments", ".history",
                   ".trash", ".search_index.json", "config.json",
                   "metadata.json", "journal.db"}


def is_safe_name(name: str) -> bool:
    """
    Validate a user-supplied folder or entry-suffix name.

    Rejects empty names, whitespace-only names, path separators,
    parent-directory traversal, Windows drive letters, reserved internal
    names, and names that would resolve outside BASE_DIR.
    """
    if not name or not isinstance(name, str):
        return False
    if not name.strip():
        return False
    if name in _RESERVED_NAMES:
        return False
    # No path separators of any flavour, no NUL bytes, no leading dot.
    if "/" in name or "\\" in name or "\x00" in name or name.startswith("."):
        return False
    # Reject ".." and anything that resolves outside BASE_DIR.
    candidate = os.path.normpath(os.path.join(BASE_DIR, name))
    if not candidate.startswith(os.path.abspath(BASE_DIR) + os.sep):
        return False
    return True


def list_folders() -> list[str]:
    """Return all user-created folder names, sorted alphabetically."""
    return sorted([
        item for item in os.listdir(BASE_DIR)
        if os.path.isdir(os.path.join(BASE_DIR, item)) and not item.startswith('.')
    ])


def list_entries(folder: str, date_str: str) -> list[str]:
    """
    Return all entry filenames in a folder for a given date string (YYYY-MM-DD).
    Sorted by entry number, with non-standard filenames sorted after standard ones.
    """
    folder_path = os.path.join(BASE_DIR, folder)
    if not os.path.exists(folder_path):
        return []

    entries = [
        f for f in os.listdir(folder_path)
        if f.startswith(f"{date_str}_") and f.endswith(".txt")
    ]

    def sort_key(filename):
        try:
            parts = filename.split('_')
            if len(parts) >= 2 and parts[1].split('.')[0].isdigit():
                return (0, int(parts[1].split('.')[0]))
            return (1, filename)
        except (IndexError, ValueError):
            return (1, filename)

    entries.sort(key=sort_key)
    return entries


def next_entry_number(folder: str, date_str: str) -> int:
    """Return the next available entry number for a given folder and date."""
    existing = list_entries(folder, date_str)
    numbers = []
    for f in existing:
        try:
            parts = f.split('_')
            if len(parts) >= 2 and parts[1].split('.')[0].isdigit():
                numbers.append(int(parts[1].split('.')[0]))
        except (IndexError, ValueError):
            continue
    return max(numbers) + 1 if numbers else 1


def read_entry(file_path: str) -> str:
    """Read and decrypt an entry file. Returns decrypted content."""
    with open(file_path, 'r', encoding='utf-8') as f:
        return decrypt_text(f.read())


def write_entry(file_path: str, content: str):
    """Encrypt and write content to an entry file (atomic write)."""
    dir_name = os.path.dirname(file_path)
    os.makedirs(dir_name, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(encrypt_text(content))
        os.replace(tmp_path, file_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def save_history_snapshot(file_path: str):
    """
    Save a timestamped snapshot of an entry to .history/ before overwriting.
    NOTE: If no password is set, encrypt_text() saves plaintext.
    The user is warned about this in remove_password().
    """
    rel_dir = normalize_path(
        os.path.relpath(os.path.dirname(file_path), BASE_DIR)
    )
    hist_dir = os.path.join(HISTORY_DIR, rel_dir, os.path.basename(file_path))
    os.makedirs(hist_dir, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + ".txt"

    try:
        old_content = read_entry(file_path)
        dst = os.path.join(hist_dir, stamp)
        fd, tmp_path = tempfile.mkstemp(dir=hist_dir, suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(encrypt_text(old_content))
            os.replace(tmp_path, dst)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except (OSError, UnicodeDecodeError) as e:
        # If snapshot fails, don't block the save — but log it.
        logger.warning("Failed to save history snapshot for %s: %s", file_path, e)


def delete_entry_file(file_path: str):
    """Delete an entry file and remove its metadata."""
    metadata = load_metadata()
    rel_path = normalize_path(os.path.relpath(file_path, BASE_DIR))

    if os.path.exists(file_path):
        os.remove(file_path)

    if rel_path in metadata:
        del metadata[rel_path]
        save_metadata(metadata)


def delete_folder_safe(folder_name: str) -> bool:
    """
    Delete a folder, but first save a timestamped backup to .history/.
    Returns True if successful, False if the backup failed.
    """
    folder_path = os.path.join(BASE_DIR, folder_name)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    recovery_path = os.path.join(
        HISTORY_DIR, f"deleted_folder_{folder_name}_{stamp}"
    )
    try:
        shutil.copytree(folder_path, recovery_path)
    except Exception as e:
        logger.error("Backup of folder %s failed: %s", folder_name, e)
        return False  # Backup failed — caller should abort deletion

    shutil.rmtree(folder_path)
    return True


def _iter_entry_files():
    """
    Yield absolute paths of every .txt entry file under BASE_DIR
    (excluding .history/, .attachments/, .templates/, .trash/).
    """
    skip = {'.attachments', '.templates', '.history', '.trash'}
    for root, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith('.')
                   and d not in ('__pycache__',)]
        for f in files:
            if f.endswith('.txt'):
                yield os.path.join(root, f)


def decrypt_all_to_plaintext(old_key: bytes, old_hmac_key: bytes) -> tuple[int, int]:
    """
    Decrypt every entry file AND every history snapshot in place, leaving the
    plaintext on disk. Used when the user removes the password entirely.

    Files that cannot be decrypted with the old key are left untouched
    (we never destroy unrecoverable data).
    Returns (decrypted_count, skipped_count).
    """
    from .crypto import _decrypt_with_key, DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER

    decrypted = 0
    skipped = 0

    # Live entries
    for entry_path in _iter_entry_files():
        try:
            with open(entry_path, 'r', encoding='utf-8') as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError) as e:
            logger.error("Could not read %s during decrypt-all: %s", entry_path, e)
            skipped += 1
            continue
        if not raw.startswith("ENCRYPTED_V1::"):
            skipped += 1
            continue
        plaintext = _decrypt_with_key(raw, old_key, old_hmac_key)
        if plaintext in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER):
            skipped += 1
            continue
        try:
            with open(entry_path, 'w', encoding='utf-8') as f:
                f.write(plaintext)
            decrypted += 1
        except OSError as e:
            logger.error("Could not rewrite %s: %s", entry_path, e)
            skipped += 1

    # History snapshots
    if os.path.exists(HISTORY_DIR):
        for root, dirs, files in os.walk(HISTORY_DIR):
            for f in files:
                if not f.endswith('.txt'):
                    continue
                hist_path = os.path.join(root, f)
                try:
                    with open(hist_path, 'r', encoding='utf-8') as fh:
                        raw = fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    logger.error("Could not read history %s: %s", hist_path, e)
                    skipped += 1
                    continue
                if not raw.startswith("ENCRYPTED_V1::"):
                    continue
                plaintext = _decrypt_with_key(raw, old_key, old_hmac_key)
                if plaintext in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER):
                    skipped += 1
                    continue
                try:
                    with open(hist_path, 'w', encoding='utf-8') as fh:
                        fh.write(plaintext)
                    decrypted += 1
                except OSError as e:
                    logger.error("Could not rewrite history %s: %s", hist_path, e)
                    skipped += 1

    logger.info("Decrypt-all complete: %d decrypted, %d skipped", decrypted, skipped)
    return decrypted, skipped


# Backwards-compat alias for the name used in main_window.py.
_decrypt_all_to_plaintext = decrypt_all_to_plaintext


def re_encrypt_all(old_key: bytes | None, old_hmac_key: bytes | None,
                   new_key: bytes, new_hmac_key: bytes) -> tuple[int, int]:
    """
    Re-encrypt every entry file AND every history snapshot from the old key
    to the new key. Used when the user sets, changes, or removes the password.

    - old_key / old_hmac_key may be None when going from "no password" to
      "password set" — in that case, plaintext files are encrypted with the
      new key and already-encrypted blobs are left untouched (we cannot
      decrypt them without the old key).
    - When old_key is provided, every ENCRYPTED_V1:: blob is decrypted with
      it and re-encrypted with the new key. Blobs that fail to decrypt are
      preserved verbatim so we never silently destroy data.

    Returns (success_count, skipped_count).
    """
    success = 0
    skipped = 0

    # Re-encrypt live entries.
    for entry_path in _iter_entry_files():
        try:
            with open(entry_path, 'r', encoding='utf-8') as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError) as e:
            logger.error("Could not read %s during re-encryption: %s", entry_path, e)
            skipped += 1
            continue

        if old_key is None:
            # No old key — only encrypt plaintext blobs, leave ciphertext alone.
            if raw.startswith("ENCRYPTED_V1::"):
                skipped += 1
                continue
            new_raw = re_encrypt_ciphertext(
                raw, b"", b"", new_key, new_hmac_key
            )
        else:
            new_raw = re_encrypt_ciphertext(
                raw, old_key, old_hmac_key, new_key, new_hmac_key
            )

        if new_raw == raw:
            # Nothing changed (either already-failed or plaintext with no new
            # key applied). Don't rewrite the file.
            skipped += 1
            continue

        # Atomic write.
        dir_name = os.path.dirname(entry_path)
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(new_raw)
            os.replace(tmp_path, entry_path)
            success += 1
        except Exception as e:
            logger.error("Could not write re-encrypted %s: %s", entry_path, e)
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            skipped += 1

    # Re-encrypt history snapshots too — they live under .history/ and
    # are also encrypted with the old key.
    if old_key is not None and os.path.exists(HISTORY_DIR):
        for root, dirs, files in os.walk(HISTORY_DIR):
            for f in files:
                if not f.endswith('.txt'):
                    continue
                hist_path = os.path.join(root, f)
                try:
                    with open(hist_path, 'r', encoding='utf-8') as fh:
                        raw = fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    logger.error("Could not read history %s: %s", hist_path, e)
                    skipped += 1
                    continue
                if not raw.startswith("ENCRYPTED_V1::"):
                    continue
                new_raw = re_encrypt_ciphertext(
                    raw, old_key, old_hmac_key, new_key, new_hmac_key
                )
                if new_raw == raw or new_raw in (DECRYPT_FAILED_PLACEHOLDER,
                                                 INTEGRITY_FAILED_PLACEHOLDER):
                    skipped += 1
                    continue
                try:
                    with open(hist_path, 'w', encoding='utf-8') as fh:
                        fh.write(new_raw)
                    success += 1
                except OSError as e:
                    logger.error("Could not rewrite history %s: %s", hist_path, e)
                    skipped += 1

    logger.info("Re-encryption complete: %d rewritten, %d skipped", success, skipped)
    return success, skipped


class SearchIndex:
    """Inverted full-text search index for fast term lookup."""

    def __init__(self):
        self._index: dict[str, set[str]] = {}
        self._index_path = os.path.join(BASE_DIR, '.search_index.json')
        self._dirty = False
        self._loaded = False

    def _tokenize(self, text: str) -> list[str]:
        return re.findall(r'[a-zA-Z0-9_\u0600-\u06FF\u0750-\u077F]+', text.lower())

    def add_entry(self, rel_path: str, content: str):
        """Index or update a single entry."""
        # Remove old entries for this path first
        self.remove_entry(rel_path)
        terms = self._tokenize(content)
        for term in set(terms):
            if term not in self._index:
                self._index[term] = set()
            self._index[term].add(rel_path)
        self._dirty = True
        # We now have authoritative in-memory state — don't let a later
        # search() call wipe it by lazy-loading a stale/empty disk index.
        self._loaded = True

    def remove_entry(self, rel_path: str):
        """Remove all index entries for a given path."""
        for term_set in self._index.values():
            term_set.discard(rel_path)
        self._dirty = True

    def search(self, term: str) -> list[str]:
        """Return sorted list of rel_paths containing the term."""
        term = term.lower()
        if not self._loaded:
            self.load()
        results = set()
        # Also match filenames
        for path in self._all_indexed_paths():
            if term in os.path.basename(path).lower():
                results.add(path)
        # Match content terms
        if term in self._index:
            results.update(self._index[term])
        return sorted(results)

    def _all_indexed_paths(self) -> set[str]:
        paths: set[str] = set()
        for term_set in self._index.values():
            paths.update(term_set)
        return paths

    def rebuild(self, metadata: dict):
        """Rebuild the entire index from disk (expensive)."""
        self._index.clear()
        for rel_path in metadata:
            full = os.path.join(BASE_DIR, rel_path)
            if not os.path.exists(full):
                continue
            try:
                with open(full, 'r', encoding='utf-8') as f:
                    content = decrypt_text(f.read())
                terms = self._tokenize(content)
                for term in set(terms):
                    if term not in self._index:
                        self._index[term] = set()
                    self._index[term].add(rel_path)
            except (OSError, UnicodeDecodeError) as e:
                logger.warning("Skipped %s during index rebuild: %s", rel_path, e)
                continue
        self._dirty = True
        self._loaded = True

    def save(self):
        """Persist index to disk as JSON."""
        serializable = {k: list(v) for k, v in self._index.items()}
        try:
            with open(self._index_path, 'w', encoding='utf-8') as f:
                json.dump(serializable, f)
        except OSError as e:
            logger.warning("Could not save search index: %s", e)
        self._dirty = False

    def load(self):
        """Load index from disk."""
        try:
            with open(self._index_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self._index = {k: set(v) for k, v in data.items()}
        except (OSError, json.JSONDecodeError) as e:
            logger.info("Search index load failed, starting fresh: %s", e)
            self._index.clear()
        self._loaded = True


# Global search index instance
search_index = SearchIndex()


def search_entries(term: str) -> list[str]:
    """Search all entries using the inverted index."""
    return search_index.search(term)
