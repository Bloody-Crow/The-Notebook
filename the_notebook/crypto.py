# crypto.py — Encryption, decryption, key derivation, and integrity
# No Qt dependencies. No app-specific dependencies. Fully testable in isolation.

import base64
import hashlib
import hmac as hmac_mod
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Sentinel returned when ciphertext is recognised but the session is locked.
LOCKED_PLACEHOLDER = "[Locked \u2014 Password Required]"
# Sentinel returned when ciphertext fails to decrypt (wrong key / corruption).
DECRYPT_FAILED_PLACEHOLDER = "[Decryption Failed \u2014 Wrong Password or Corrupted Data]"
# Sentinel returned when the HMAC integrity check fails.
INTEGRITY_FAILED_PLACEHOLDER = "[Decryption Failed \u2014 Integrity Check Failed]"


def derive_key(password: str, salt_hex: str) -> bytes:
    """Derive a 32-byte AES key from a password and hex salt using PBKDF2."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=bytes.fromhex(salt_hex),
        iterations=480000
    )
    return kdf.derive(password.encode())


def _derive_hmac_key(key: bytes) -> bytes:
    """
    Derive a separate 32-byte HMAC sub-key from the master AES key.

    Uses PBKDF2 with a fixed salt and 1 iteration — this is effectively
    HKDF-extract-style sub-key derivation from an already-strong master key,
    not password-based key derivation (so the high iteration count is not
    needed here).
    """
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"notebook-hmac-v1",
        iterations=1
    )
    return kdf.derive(key)


def _encrypt_with_key(plaintext: str, key: bytes, hmac_key: bytes) -> str:
    """
    Stateless encryption with an explicit key pair.
    Used by re_encrypt_all() so the new key can be applied before it becomes
    the active session key.
    """
    aesgcm = AESGCM(key)
    nonce = secrets.token_bytes(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode('utf-8'), None)
    payload = nonce + ciphertext
    b64_payload = base64.b64encode(payload).decode('utf-8')
    mac = hmac_mod.new(hmac_key, payload, hashlib.sha256).digest()
    b64_mac = base64.b64encode(mac).decode('utf-8')
    return f"ENCRYPTED_V1::{b64_payload}::{b64_mac}"


def _decrypt_with_key(ciphertext_raw: str, key: bytes, hmac_key: bytes) -> str:
    """
    Stateless decryption with an explicit key pair.
    Returns the plaintext on success, or one of the *_PLACEHOLDER sentinels
    on failure. Plaintext (un-encrypted) input is passed through unchanged.
    """
    if not ciphertext_raw.startswith("ENCRYPTED_V1::"):
        return ciphertext_raw
    try:
        parts = ciphertext_raw.split("::")
        if len(parts) == 3:
            b64_payload, b64_mac = parts[1], parts[2]
            payload = base64.b64decode(b64_payload, validate=True)
            expected_mac = base64.b64decode(b64_mac, validate=True)
            actual_mac = hmac_mod.new(hmac_key, payload, hashlib.sha256).digest()
            if not hmac_mod.compare_digest(actual_mac, expected_mac):
                return INTEGRITY_FAILED_PLACEHOLDER
        else:
            payload = base64.b64decode(parts[1], validate=True)
        return AESGCM(key).decrypt(payload[:12], payload[12:], None).decode('utf-8')
    except InvalidTag:
        return DECRYPT_FAILED_PLACEHOLDER
    except (ValueError, base64.binascii.Error):
        # Malformed base64, bad padding, wrong segment count, etc.
        return DECRYPT_FAILED_PLACEHOLDER


class CryptoManager:
    """
    Owns the session key and all crypto operations.
    Nothing outside this class should ever touch _key directly.
    Uses mutable bytearray so we can zero keys on lock().
    """

    def __init__(self):
        self._key: bytearray | None = None
        self._hmac_key: bytearray | None = None

    def unlock(self, password: str, salt_hex: str) -> bool:
        """Derive and store the key from a password. Returns True on success."""
        try:
            key_bytes = derive_key(password, salt_hex)
            self._key = bytearray(key_bytes)
            self._hmac_key = bytearray(_derive_hmac_key(key_bytes))
            return True
        except Exception:
            return False

    def lock(self):
        """Securely wipe the key from memory."""
        if self._key is not None:
            for i in range(len(self._key)):
                self._key[i] = 0
            self._key = None
        if self._hmac_key is not None:
            for i in range(len(self._hmac_key)):
                self._hmac_key[i] = 0
            self._hmac_key = None

    def is_unlocked(self) -> bool:
        """Returns True if a key is currently loaded."""
        return self._key is not None

    def get_key(self) -> bytes | None:
        """Returns the raw key. Only use this for hmac.compare_digest() checks."""
        return bytes(self._key) if self._key else None

    def get_hmac_key(self) -> bytes | None:
        """Returns the raw HMAC key. Used by re_encrypt_all()."""
        return bytes(self._hmac_key) if self._hmac_key else None

    def encrypt(self, plaintext: str) -> str:
        """
        Encrypt a string with AES-GCM + HMAC integrity tag.
        Returns plaintext unchanged if no key is loaded.
        Format: ENCRYPTED_V1::{base64(payload)}::{base64(hmac)}
        """
        if self._key is None:
            return plaintext
        return _encrypt_with_key(plaintext, bytes(self._key), bytes(self._hmac_key))

    def decrypt(self, ciphertext_raw: str) -> str:
        """
        Decrypt a string. Handles unencrypted, corrupted, and legacy data.
        Legacy ENCRYPTED_V1:: entries (without HMAC) are still accepted.
        """
        if not ciphertext_raw.startswith("ENCRYPTED_V1::"):
            return ciphertext_raw
        if self._key is None:
            return LOCKED_PLACEHOLDER
        return _decrypt_with_key(
            ciphertext_raw, bytes(self._key), bytes(self._hmac_key)
        )

    def encrypt_bytes(self, data: bytes) -> bytes:
        """
        Encrypt raw bytes (for attachments).

        Returns a self-describing blob:
            b"NBENC1" + 12-byte nonce + ciphertext (incl. GCM tag) + 32-byte HMAC

        The HMAC provides defence-in-depth on top of GCM's built-in auth tag,
        consistent with the text encryption design.
        Returns plaintext unchanged if no key is loaded.
        """
        if self._key is None:
            return data
        aesgcm = AESGCM(bytes(self._key))
        nonce = secrets.token_bytes(12)
        ciphertext = aesgcm.encrypt(nonce, data, None)
        payload = nonce + ciphertext
        mac = hmac_mod.new(bytes(self._hmac_key), payload, hashlib.sha256).digest()
        return b"NBENC1" + payload + mac

    def decrypt_bytes(self, blob: bytes) -> bytes:
        """
        Decrypt a blob produced by encrypt_bytes().
        Returns the original plaintext bytes.
        If the blob doesn't start with b"NBENC1", it's treated as plaintext
        (backward compat for attachments stored before encryption was enabled).
        """
        if not blob.startswith(b"NBENC1"):
            return blob
        if self._key is None:
            raise ValueError("Cannot decrypt — journal is locked")
        # Strip the 6-byte magic, then extract payload + 32-byte HMAC.
        rest = blob[6:]
        if len(rest) < 44:  # 12 nonce + 16 GCM tag + 32 HMAC minimum
            raise ValueError("Corrupted encrypted blob — too short")
        mac = rest[-32:]
        payload = rest[:-32]
        # Verify HMAC first (defence-in-depth).
        expected_mac = hmac_mod.new(
            bytes(self._hmac_key), payload, hashlib.sha256
        ).digest()
        if not hmac_mod.compare_digest(mac, expected_mac):
            raise ValueError("Attachment integrity check failed")
        nonce = payload[:12]
        ciphertext = payload[12:]
        return AESGCM(bytes(self._key)).decrypt(nonce, ciphertext, None)


crypto = CryptoManager()


def encrypt_text(plaintext: str) -> str:
    return crypto.encrypt(plaintext)


def decrypt_text(ciphertext_raw: str) -> str:
    return crypto.decrypt(ciphertext_raw)


def re_encrypt_ciphertext(ciphertext_raw: str,
                          old_key: bytes, old_hmac_key: bytes,
                          new_key: bytes, new_hmac_key: bytes) -> str:
    """
    Re-encrypt a single ciphertext blob from the old key to the new key.

    - Plaintext (un-encrypted) input is re-encrypted with the new key (this is
      the "user just set a password for the first time" case).
    - Already-encrypted input is decrypted with the old key, then re-encrypted
      with the new key.
    - If the old key cannot decrypt the blob (corruption / wrong key), the
      original ciphertext is returned UNCHANGED so we never silently destroy
      data the caller may still be able to recover later.

    Returns the new ciphertext string.
    """
    if not ciphertext_raw.startswith("ENCRYPTED_V1::"):
        # Plaintext on disk — encrypt with the new key.
        return _encrypt_with_key(ciphertext_raw, new_key, new_hmac_key)

    plaintext = _decrypt_with_key(ciphertext_raw, old_key, old_hmac_key)
    if plaintext in (DECRYPT_FAILED_PLACEHOLDER, INTEGRITY_FAILED_PLACEHOLDER):
        # Could not recover plaintext with the old key. Preserve the original
        # blob rather than overwriting it with a placeholder.
        return ciphertext_raw
    return _encrypt_with_key(plaintext, new_key, new_hmac_key)
