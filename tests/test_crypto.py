# tests/test_crypto.py — Unit tests for crypto.py (no Qt required).

import pytest

from the_notebook.crypto import (
    CryptoManager, crypto, derive_key, encrypt_text, decrypt_text,
    re_encrypt_ciphertext, _encrypt_with_key, _decrypt_with_key,
    _derive_hmac_key,
    LOCKED_PLACEHOLDER, DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER,
)


# ─────────────────────────────────────────────────────────────────────
# Key derivation
# ─────────────────────────────────────────────────────────────────────

def test_derive_key_is_deterministic():
    """Same password + salt must always yield the same key."""
    salt = "a1b2c3d4e5f6a7b8"
    k1 = derive_key("hunter2", salt)
    k2 = derive_key("hunter2", salt)
    assert k1 == k2
    assert len(k1) == 32  # AES-256


def test_derive_key_differs_per_password():
    salt = "a1b2c3d4e5f6a7b8"
    assert derive_key("hunter2", salt) != derive_key("hunter3", salt)


def test_derive_key_differs_per_salt():
    """Different salts must yield different keys even for the same password."""
    s1 = "a1b2c3d4e5f6a7b8"
    s2 = "0000000000000000"
    assert derive_key("hunter2", s1) != derive_key("hunter2", s2)


def test_derive_key_rejects_bad_salt_hex():
    """A non-hex salt should raise, not silently produce a broken key."""
    with pytest.raises(ValueError):
        derive_key("hunter2", "not-hex!!")


# ─────────────────────────────────────────────────────────────────────
# HMAC key derivation
# ─────────────────────────────────────────────────────────────────────

def test_hmac_key_differs_from_master_key():
    """The HMAC sub-key must be different from the master AES key."""
    master = derive_key("hunter2", "a1b2c3d4e5f6a7b8")
    hmac_key = _derive_hmac_key(master)
    assert hmac_key != master
    assert len(hmac_key) == 32


def test_hmac_key_is_deterministic():
    master = derive_key("hunter2", "a1b2c3d4e5f6a7b8")
    assert _derive_hmac_key(master) == _derive_hmac_key(master)


# ─────────────────────────────────────────────────────────────────────
# Encrypt / decrypt round-trip
# ─────────────────────────────────────────────────────────────────────

def test_encrypt_decrypt_roundtrip_ascii():
    cm = CryptoManager()
    cm.unlock("correct horse battery staple", "a1b2c3d4e5f6a7b8")
    plaintext = "Hello, world!"
    ciphertext = cm.encrypt(plaintext)
    assert ciphertext != plaintext
    assert ciphertext.startswith("ENCRYPTED_V1::")
    assert cm.decrypt(ciphertext) == plaintext
    cm.lock()


def test_encrypt_decrypt_roundtrip_unicode():
    """Persian, emoji, and mixed-script content must survive the round trip."""
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    plaintext = "سلام دنیا 🌍 — mixed English & فارسی"
    assert cm.decrypt(cm.encrypt(plaintext)) == plaintext
    cm.lock()


def test_encrypt_decrypt_roundtrip_empty_string():
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    assert cm.decrypt(cm.encrypt("")) == ""
    cm.lock()


def test_encrypt_produces_different_ciphertexts_for_same_plaintext():
    """Each encryption must use a fresh random nonce, so two encryptions of
    the same plaintext must NOT produce identical ciphertext."""
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    pt = "same plaintext"
    c1 = cm.encrypt(pt)
    c2 = cm.encrypt(pt)
    assert c1 != c2
    assert cm.decrypt(c1) == pt
    assert cm.decrypt(c2) == pt
    cm.lock()


def test_encrypt_with_no_key_returns_plaintext_unchanged():
    """When no password is set, encryption is a no-op (plaintext on disk)."""
    cm = CryptoManager()
    assert not cm.is_unlocked()
    assert cm.encrypt("hello") == "hello"


def test_decrypt_plaintext_when_locked_returns_plaintext():
    """Un-encrypted entries must be readable even when no key is loaded."""
    cm = CryptoManager()
    assert cm.decrypt("just some text") == "just some text"


def test_decrypt_encrypted_when_locked_returns_placeholder():
    cm = CryptoManager()
    # Encrypt under one key, then lock, then try to decrypt.
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    ct = cm.encrypt("secret")
    cm.lock()
    assert cm.decrypt(ct) == LOCKED_PLACEHOLDER


def test_decrypt_with_wrong_key_returns_failed_placeholder():
    """An encrypted blob must NOT decrypt under a different key. The HMAC
    check (or GCM's own tag) catches this — either sentinel is acceptable."""
    cm1 = CryptoManager()
    cm1.unlock("right-password", "a1b2c3d4e5f6a7b8")
    ct = cm1.encrypt("secret")

    cm2 = CryptoManager()
    cm2.unlock("wrong-password", "a1b2c3d4e5f6a7b8")
    result = cm2.decrypt(ct)
    assert result in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER)


# ─────────────────────────────────────────────────────────────────────
# Integrity (HMAC)
# ─────────────────────────────────────────────────────────────────────

def test_tampered_ciphertext_fails_integrity():
    """If either the payload or the HMAC is altered, decryption must fail."""
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    ct = cm.encrypt("secret")
    # Flip a character in the payload segment.
    parts = ct.split("::")
    tampered_payload = parts[1][:-1] + ("A" if parts[1][-1] != "A" else "B")
    tampered = f"ENCRYPTED_V1::{tampered_payload}::{parts[2]}"
    # Either the HMAC check fails first, or GCM's own tag fails — both are
    # acceptable. What is NOT acceptable is returning the original plaintext.
    result = cm.decrypt(tampered)
    assert result in (INTEGRITY_FAILED_PLACEHOLDER, DECRYPT_FAILED_PLACEHOLDER)


def test_tampered_hmac_fails_integrity():
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    ct = cm.encrypt("secret")
    parts = ct.split("::")
    tampered_mac = parts[2][:-1] + ("A" if parts[2][-1] != "A" else "B")
    tampered = f"ENCRYPTED_V1::{parts[1]}::{tampered_mac}"
    assert cm.decrypt(tampered) == INTEGRITY_FAILED_PLACEHOLDER


# ─────────────────────────────────────────────────────────────────────
# Legacy format (no HMAC) backward compatibility
# ─────────────────────────────────────────────────────────────────────

def test_legacy_format_without_hmac_still_decrypts():
    """Entries written before the HMAC field was added must still decrypt."""
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    # Build a legacy-format blob manually: ENCRYPTED_V1::{payload} (no ::mac).
    full = cm.encrypt("legacy content")
    legacy = "ENCRYPTED_V1::" + full.split("::")[1]
    assert cm.decrypt(legacy) == "legacy content"


# ─────────────────────────────────────────────────────────────────────
# Module-level convenience functions
# ─────────────────────────────────────────────────────────────────────

def test_encrypt_text_decrypt_text_use_global_session():
    """The module-level helpers must use the shared global CryptoManager."""
    crypto.unlock("pw", "a1b2c3d4e5f6a7b8")
    try:
        assert decrypt_text(encrypt_text("hi")) == "hi"
    finally:
        crypto.lock()


# ─────────────────────────────────────────────────────────────────────
# Re-encryption (the password-change data-loss fix)
# ─────────────────────────────────────────────────────────────────────

def test_re_encrypt_ciphertext_encrypted_to_new_key():
    """An encrypted blob re-encrypted with a new key must decrypt under the
    new key (and NOT under the old key)."""
    old_pw, new_pw = "old-password", "new-password"
    salt_old, salt_new = "a1b2c3d4e5f6a7b8", "b2c3d4e5f6a7b8c9"
    old_key = derive_key(old_pw, salt_old)
    old_hmac = _derive_hmac_key(old_key)
    new_key = derive_key(new_pw, salt_new)
    new_hmac = _derive_hmac_key(new_key)

    original = _encrypt_with_key("my secret diary", old_key, old_hmac)
    re_encrypted = re_encrypt_ciphertext(original, old_key, old_hmac,
                                         new_key, new_hmac)
    assert re_encrypted != original
    # Decrypts under the NEW key.
    assert _decrypt_with_key(re_encrypted, new_key, new_hmac) == "my secret diary"
    # Does NOT decrypt under the OLD key anymore. The HMAC check (or GCM's
    # own tag) catches this — either sentinel is acceptable.
    result = _decrypt_with_key(re_encrypted, old_key, old_hmac)
    assert result in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER)


def test_re_encrypt_ciphertext_plaintext_to_encrypted():
    """When going from 'no password' to 'password set', plaintext on disk
    must be encrypted with the new key."""
    new_key = derive_key("new-pw", "a1b2c3d4e5f6a7b8")
    new_hmac = _derive_hmac_key(new_key)

    plaintext = "i was never encrypted"
    result = re_encrypt_ciphertext(plaintext, None, None, new_key, new_hmac)
    assert result != plaintext
    assert result.startswith("ENCRYPTED_V1::")
    assert _decrypt_with_key(result, new_key, new_hmac) == plaintext


def test_re_encrypt_ciphertext_preserves_unrecoverable_blobs():
    """If the old key cannot decrypt the blob, the original must be returned
    unchanged so we never silently destroy data."""
    good_key = derive_key("right", "a1b2c3d4e5f6a7b8")
    good_hmac = _derive_hmac_key(good_key)
    bad_key = derive_key("wrong", "a1b2c3d4e5f6a7b8")
    bad_hmac = _derive_hmac_key(bad_key)

    original = _encrypt_with_key("secret", good_key, good_hmac)
    result = re_encrypt_ciphertext(original, bad_key, bad_hmac,
                                   good_key, good_hmac)
    assert result == original  # preserved verbatim


# ─────────────────────────────────────────────────────────────────────
# Key lifecycle
# ─────────────────────────────────────────────────────────────────────

def test_lock_clears_key():
    cm = CryptoManager()
    cm.unlock("pw", "a1b2c3d4e5f6a7b8")
    assert cm.is_unlocked()
    assert cm.get_key() is not None
    cm.lock()
    assert not cm.is_unlocked()
    assert cm.get_key() is None
    assert cm.get_hmac_key() is None


def test_unlock_with_bad_salt_returns_false():
    cm = CryptoManager()
    assert cm.unlock("pw", "not-hex!!") is False
    assert not cm.is_unlocked()
