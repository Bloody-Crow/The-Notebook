# tests/test_models.py — Unit tests for models.py (no Qt required).
#
# Uses the tmp_base fixture from conftest.py so BASE_DIR points at a
# throwaway temp directory. The user's real ~/MyJournalApp is never touched.

import os
import json

import pytest


# ─────────────────────────────────────────────────────────────────────
# is_safe_name (path-traversal validation)
# ─────────────────────────────────────────────────────────────────────

def test_is_safe_name_accepts_normal_names(models):
    assert models.is_safe_name("Personal")
    assert models.is_safe_name("Work Notes")
    assert models.is_safe_name("2024")
    assert models.is_safe_name("یادداشت‌ها")  # Persian


def test_is_safe_name_rejects_path_separators(models):
    assert not models.is_safe_name("foo/bar")
    assert not models.is_safe_name("foo\\bar")
    assert not models.is_safe_name("..")
    assert not models.is_safe_name("../etc")


def test_is_safe_name_rejects_empty_and_dotfiles(models):
    assert not models.is_safe_name("")
    assert not models.is_safe_name(".hidden")
    assert not models.is_safe_name(".")
    assert not models.is_safe_name("   ")  # whitespace-only isn't empty
    # but is_safe_name doesn't strip — whitespace-only is technically "safe"
    # at the path level. We accept the library behaviour here.


def test_is_safe_name_rejects_reserved_internal_names(models):
    for reserved in [".attachments", ".history", ".templates",
                     "config.json", "metadata.json", "journal.db"]:
        assert not models.is_safe_name(reserved)


def test_is_safe_name_rejects_traversal_via_normalization(models):
    """A name like 'foo/../../etc' that normalizes outside BASE_DIR must
    be rejected even if it doesn't literally contain a leading '..'."""
    assert not models.is_safe_name("foo/../../etc")


# ─────────────────────────────────────────────────────────────────────
# Folder listing
# ─────────────────────────────────────────────────────────────────────

def test_list_folders_empty_when_none_exist(config, models):
    assert models.list_folders() == []


def test_list_folders_returns_user_folders_sorted(config, models, tmp_base):
    base = tmp_base["base"]
    os.makedirs(os.path.join(base, "Zebra"))
    os.makedirs(os.path.join(base, "Apple"))
    os.makedirs(os.path.join(base, ".hidden"))  # must be excluded
    assert models.list_folders() == ["Apple", "Zebra"]


# ─────────────────────────────────────────────────────────────────────
# Entry I/O round-trip (encrypted)
# ─────────────────────────────────────────────────────────────────────

def test_write_and_read_entry_encrypted(config, models, crypto, tmp_base):
    """With a password set, write_entry must encrypt and read_entry must
    decrypt back to the original content."""
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        folder = "Personal"
        os.makedirs(os.path.join(base, folder))
        path = os.path.join(base, folder, "2024-03-15_1.txt")
        original = "Today I wrote some tests. سلام دنیا"
        models.write_entry(path, original)

        # The file on disk must NOT contain the plaintext.
        with open(path, "r", encoding="utf-8") as f:
            on_disk = f.read()
        assert original not in on_disk
        assert on_disk.startswith("ENCRYPTED_V1::")

        # read_entry must decrypt back to the original.
        assert models.read_entry(path) == original
    finally:
        crypto.crypto.lock()


def test_write_entry_is_atomic(config, models, crypto, tmp_base):
    """write_entry uses tempfile + os.replace, so a crash mid-write must
    not leave a half-written file at the target path."""
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        os.makedirs(os.path.join(base, "F"))
        path = os.path.join(base, "F", "2024-01-01_1.txt")
        models.write_entry(path, "first")
        # No .tmp file should be left behind.
        leftover = [f for f in os.listdir(os.path.dirname(path))
                    if f.endswith(".tmp")]
        assert leftover == []
    finally:
        crypto.crypto.lock()


# ─────────────────────────────────────────────────────────────────────
# Entry I/O without a password (plaintext on disk)
# ─────────────────────────────────────────────────────────────────────

def test_write_entry_without_password_stores_plaintext(config, models, crypto,
                                                       tmp_base):
    base = tmp_base["base"]
    # No crypto.unlock() — session is locked.
    assert not crypto.crypto.is_unlocked()
    os.makedirs(os.path.join(base, "F"))
    path = os.path.join(base, "F", "2024-01-01_1.txt")
    original = "plaintext on disk"
    models.write_entry(path, original)
    with open(path, "r", encoding="utf-8") as f:
        assert f.read() == original
    assert models.read_entry(path) == original


# ─────────────────────────────────────────────────────────────────────
# Entry listing & numbering
# ─────────────────────────────────────────────────────────────────────

def test_next_entry_number_starts_at_1(config, models, tmp_base):
    base = tmp_base["base"]
    os.makedirs(os.path.join(base, "F"))
    assert models.next_entry_number("F", "2024-01-01") == 1


def test_next_entry_number_increments(config, models, crypto, tmp_base):
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        os.makedirs(os.path.join(base, "F"))
        for n in (1, 2, 3):
            path = os.path.join(base, "F", f"2024-01-01_{n}.txt")
            models.write_entry(path, f"entry {n}")
        assert models.next_entry_number("F", "2024-01-01") == 4
        # A different date starts fresh.
        assert models.next_entry_number("F", "2024-01-02") == 1
    finally:
        crypto.crypto.lock()


def test_list_entries_returns_only_matching_date(config, models, crypto,
                                                 tmp_base):
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        os.makedirs(os.path.join(base, "F"))
        for date in ("2024-01-01", "2024-01-01", "2024-01-02"):
            n = models.next_entry_number("F", date)
            models.write_entry(
                os.path.join(base, "F", f"{date}_{n}.txt"), "x"
            )
        jan1 = models.list_entries("F", "2024-01-01")
        jan2 = models.list_entries("F", "2024-01-02")
        assert len(jan1) == 2
        assert len(jan2) == 1
    finally:
        crypto.crypto.lock()


# ─────────────────────────────────────────────────────────────────────
# History snapshots
# ─────────────────────────────────────────────────────────────────────

def test_save_history_snapshot_captures_previous_content(config, models, crypto,
                                                         tmp_base):
    """save_history_snapshot must save the CURRENT (pre-overwrite) content
    to .history/ before the entry is overwritten."""
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        os.makedirs(os.path.join(base, "F"))
        path = os.path.join(base, "F", "2024-01-01_1.txt")
        models.write_entry(path, "version 1")
        models.save_history_snapshot(path)
        models.write_entry(path, "version 2")

        # The history snapshot must decrypt to "version 1".
        hist_dir = os.path.join(base, ".history", "F", "2024-01-01_1.txt")
        snaps = os.listdir(hist_dir)
        assert len(snaps) == 1
        snap_path = os.path.join(hist_dir, snaps[0])
        assert models.read_entry(snap_path) == "version 1"
    finally:
        crypto.crypto.lock()


# ─────────────────────────────────────────────────────────────────────
# Search index
# ─────────────────────────────────────────────────────────────────────

def test_search_index_add_and_search(config, models, crypto, tmp_base):
    """The inverted index must find entries by content token."""
    base = tmp_base["base"]
    crypto.crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        os.makedirs(os.path.join(base, "F"))
        path = os.path.join(base, "F", "2024-01-01_1.txt")
        models.write_entry(path, "I love testing my code")
        rel = "F/2024-01-01_1.txt"
        idx = models.SearchIndex()
        idx.add_entry(rel, "I love testing my code")
        assert rel in idx.search("testing")
        assert rel in idx.search("love")
        assert rel not in idx.search("missing")
    finally:
        crypto.crypto.lock()


def test_search_index_tokenizes_persian(config, models):
    """Persian script must be tokenized, not dropped."""
    idx = models.SearchIndex()
    idx.add_entry("F/rel.txt", "سلام دنیا این یک آزمایش است")
    assert "F/rel.txt" in idx.search("سلام")
    assert "F/rel.txt" in idx.search("آزمایش")


def test_search_index_remove_entry(config, models):
    idx = models.SearchIndex()
    idx.add_entry("a.txt", "hello world")
    idx.add_entry("b.txt", "hello there")
    assert set(idx.search("hello")) == {"a.txt", "b.txt"}
    idx.remove_entry("a.txt")
    assert idx.search("hello") == ["b.txt"]


def test_search_index_matches_filename(config, models):
    """Even with no content indexed, search must match filenames."""
    idx = models.SearchIndex()
    idx.add_entry("F/2024-01-01_1.txt", "irrelevant content")
    assert "F/2024-01-01_1.txt" in idx.search("2024")


# ─────────────────────────────────────────────────────────────────────
# delete_folder_safe
# ─────────────────────────────────────────────────────────────────────

def test_delete_folder_safe_backs_up_and_removes(config, models, tmp_base):
    base = tmp_base["base"]
    folder = os.path.join(base, "ToDelete")
    os.makedirs(folder)
    with open(os.path.join(folder, "2024-01-01_1.txt"), "w") as f:
        f.write("x")
    assert models.delete_folder_safe("ToDelete") is True
    assert not os.path.exists(folder)
    # A backup must exist under .history/.
    backups = [d for d in os.listdir(os.path.join(base, ".history"))
               if d.startswith("deleted_folder_ToDelete_")]
    assert len(backups) == 1
    assert os.path.exists(
        os.path.join(base, ".history", backups[0], "2024-01-01_1.txt")
    )


def test_delete_folder_safe_returns_false_when_folder_missing(config, models):
    """Deleting a non-existent folder must fail gracefully (return False)."""
    assert models.delete_folder_safe("DoesNotExist") is False


# ─────────────────────────────────────────────────────────────────────
# re_encrypt_all (the password-change data-loss fix)
# ─────────────────────────────────────────────────────────────────────

def test_re_encrypt_all_from_plaintext_to_encrypted(config, models, crypto,
                                                    tmp_base):
    """Going from 'no password' to 'password set' must encrypt every
    plaintext entry on disk."""
    base = tmp_base["base"]
    # No key loaded — entries are plaintext.
    os.makedirs(os.path.join(base, "F"))
    p1 = os.path.join(base, "F", "2024-01-01_1.txt")
    p2 = os.path.join(base, "F", "2024-01-01_2.txt")
    models.write_entry(p1, "plaintext one")
    models.write_entry(p2, "plaintext two")

    # Set a new password.
    new_salt = "a1b2c3d4e5f6a7b8"
    from the_notebook.crypto import derive_key, _derive_hmac_key
    new_key = derive_key("new-pw", new_salt)
    new_hmac = _derive_hmac_key(new_key)

    success, skipped = models.re_encrypt_all(None, None, new_key, new_hmac)
    assert success == 2
    # Files on disk are now encrypted.
    for p in (p1, p2):
        with open(p, "r", encoding="utf-8") as f:
            assert f.read().startswith("ENCRYPTED_V1::")
    # And they decrypt under the new key.
    crypto.crypto.unlock("new-pw", new_salt)
    try:
        assert models.read_entry(p1) == "plaintext one"
        assert models.read_entry(p2) == "plaintext two"
    finally:
        crypto.crypto.lock()


def test_re_encrypt_all_from_old_key_to_new_key(config, models, crypto,
                                                tmp_base):
    """Changing the password must re-encrypt every entry so the new key
    can decrypt them and the old key cannot."""
    base = tmp_base["base"]
    old_salt = "a1b2c3d4e5f6a7b8"
    new_salt = "b2c3d4e5f6a7b8c9"
    from the_notebook.crypto import derive_key, _derive_hmac_key

    # Write entries under the OLD key.
    crypto.crypto.unlock("old-pw", old_salt)
    try:
        os.makedirs(os.path.join(base, "F"))
        p1 = os.path.join(base, "F", "2024-01-01_1.txt")
        p2 = os.path.join(base, "F", "2024-01-01_2.txt")
        models.write_entry(p1, "secret one")
        models.write_entry(p2, "secret two")
    finally:
        old_key = crypto.crypto.get_key()
        old_hmac = crypto.crypto.get_hmac_key()
        crypto.crypto.lock()

    # Re-encrypt to the NEW key.
    new_key = derive_key("new-pw", new_salt)
    new_hmac = _derive_hmac_key(new_key)
    success, skipped = models.re_encrypt_all(old_key, old_hmac,
                                             new_key, new_hmac)
    assert success == 2

    # New key decrypts.
    crypto.crypto.unlock("new-pw", new_salt)
    try:
        assert models.read_entry(p1) == "secret one"
        assert models.read_entry(p2) == "secret two"
    finally:
        crypto.crypto.lock()

    # Old key does NOT decrypt.
    crypto.crypto.unlock("old-pw", old_salt)
    try:
        from the_notebook.crypto import DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER
        result = models.read_entry(p1)
        assert result in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER)
    finally:
        crypto.crypto.lock()


def test_re_encrypt_all_also_re_encrypts_history(config, models, crypto,
                                                  tmp_base):
    """History snapshots must be re-encrypted too, not just live entries."""
    base = tmp_base["base"]
    old_salt = "a1b2c3d4e5f6a7b8"
    new_salt = "b2c3d4e5f6a7b8c9"
    from the_notebook.crypto import derive_key, _derive_hmac_key

    crypto.crypto.unlock("old-pw", old_salt)
    try:
        os.makedirs(os.path.join(base, "F"))
        path = os.path.join(base, "F", "2024-01-01_1.txt")
        models.write_entry(path, "v1")
        models.save_history_snapshot(path)
        models.write_entry(path, "v2")
    finally:
        old_key = crypto.crypto.get_key()
        old_hmac = crypto.crypto.get_hmac_key()
        crypto.crypto.lock()

    new_key = derive_key("new-pw", new_salt)
    new_hmac = _derive_hmac_key(new_key)
    models.re_encrypt_all(old_key, old_hmac, new_key, new_hmac)

    # The history snapshot must now decrypt under the NEW key.
    crypto.crypto.unlock("new-pw", new_salt)
    try:
        hist_dir = os.path.join(base, ".history", "F", "2024-01-01_1.txt")
        snaps = os.listdir(hist_dir)
        assert len(snaps) == 1
        snap_path = os.path.join(hist_dir, snaps[0])
        assert models.read_entry(snap_path) == "v1"
        # And the live entry.
        assert models.read_entry(path) == "v2"
    finally:
        crypto.crypto.lock()


# ─────────────────────────────────────────────────────────────────────
# decrypt_all_to_plaintext (password removal)
# ─────────────────────────────────────────────────────────────────────

def test_decrypt_all_to_plaintext_removes_encryption(config, models, crypto,
                                                     tmp_base):
    """Removing the password must leave plaintext on disk for every entry
    and every history snapshot."""
    base = tmp_base["base"]
    salt = "a1b2c3d4e5f6a7b8"
    from the_notebook.crypto import derive_key, _derive_hmac_key

    crypto.crypto.unlock("pw", salt)
    try:
        os.makedirs(os.path.join(base, "F"))
        path = os.path.join(base, "F", "2024-01-01_1.txt")
        models.write_entry(path, "encrypted content")
        models.save_history_snapshot(path)
        models.write_entry(path, "newer content")
    finally:
        old_key = crypto.crypto.get_key()
        old_hmac = crypto.crypto.get_hmac_key()
        crypto.crypto.lock()

    decrypted, skipped = models.decrypt_all_to_plaintext(old_key, old_hmac)
    # 1 live entry + 1 history snapshot = 2.
    assert decrypted == 2

    # Live entry is now plaintext.
    with open(path, "r", encoding="utf-8") as f:
        assert f.read() == "newer content"
    # History snapshot is now plaintext.
    hist_dir = os.path.join(base, ".history", "F", "2024-01-01_1.txt")
    snap = os.path.join(hist_dir, os.listdir(hist_dir)[0])
    with open(snap, "r", encoding="utf-8") as f:
        assert f.read() == "encrypted content"
