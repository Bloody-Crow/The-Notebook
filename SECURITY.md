# Security Policy

## Supported Versions

The Notebook is a personal project. Only the latest release on the `main`
branch receives security fixes.

| Version | Supported          |
|---------|--------------------|
| latest  | :white_check_mark: |
| older   | :x:                |

## Reporting a Vulnerability

If you discover a security vulnerability, **please do not open a public
GitHub issue**. Instead, report it privately:

1. Go to the project's **Security** tab on GitHub and click
   **"Report a vulnerability"**, **or**
2. Email the maintainer directly (see the profile at
   https://github.com/Bloody-Crow).

Please include:
- A clear description of the issue and its impact.
- Steps to reproduce (a minimal script is ideal).
- Your assessment of severity and any suggested fix.

You should receive an initial response within **7 days**. Please do not
disclose the issue publicly until a fix has been released.

## Threat Model

The Notebook is designed for a **single-user, single-device** scenario where
the user wants to protect their journal against casual inspection of the
files on disk (e.g. a laptop left unlocked, a stolen backup drive, a shared
family computer).

It is **not** a defence against:
- A determined attacker with full disk access who can modify the application
  binary, keylog the password, or dump process memory.
- Side-channel attacks, cold-boot attacks, or evil-maid attacks.
- Multi-user / cloud-hosted scenarios.

If your threat model includes any of the above, use a dedicated tool such as
VeraCrypt, age, or GPG with a hardware token instead.

## Cryptographic Design

### Key derivation
- The user's password is run through **PBKDF2-HMAC-SHA256** with
  **480 000 iterations** and a per-installation 16-byte random salt to
  produce a 32-byte AES key.
- The iteration count meets the current OWASP recommendation (>= 600k for
  SHA-256 as of 2023); 480k is within the same order of magnitude and was
  chosen as a balance between security and unlock latency on low-end
  hardware. It is a single constant in `crypto.derive_key()` — raise it
  freely.

### Encryption
- Entries are encrypted with **AES-256-GCM** (an authenticated encryption
  mode). A fresh 12-byte random nonce is generated for every encryption.
- On top of GCM's built-in authentication tag, an additional
  **HMAC-SHA256** is computed over the ciphertext+nonce and stored
  alongside it. This is defence-in-depth: even though GCM already provides
  authentication, the extra HMAC is verified with `hmac.compare_digest()`
  before any decryption is attempted, so tampered entries are rejected
  without ever being fed to the GCM decoder.

### On-disk format
```
ENCRYPTED_V1::{base64(nonce || ciphertext)}::{base64(hmac)}
```
Legacy entries written before the HMAC field was added
(`ENCRYPTED_V1::{base64(payload)}` with no third segment) are still
accepted for backward compatibility, but new writes always include the
HMAC.

### Key lifecycle
- The derived key is held in a mutable `bytearray` so that `lock()` can
  overwrite it with zeros before dropping the reference.
- Note: this is best-effort in CPython. The `cryptography` library keeps
  its own internal copies of key material during operations, and Python's
  garbage collector may not immediately reclaim freed memory. Treat
  `lock()` as "make recovery impractical for a casual attacker", not as
  a guarantee against memory forensics.

### Password change / removal
Changing or removing the password re-encrypts **every** entry file and
**every** history snapshot on disk:
- **Set password** (plaintext → encrypted): all plaintext entries are
  encrypted with the new key.
- **Change password** (encrypted → re-encrypted): each entry is decrypted
  with the old key and re-encrypted with the new key.
- **Remove password** (encrypted → plaintext): each entry is decrypted
  in place and written back as plaintext.

If a particular blob cannot be decrypted with the old key (corruption,
wrong key, partial migration), it is **left untouched** rather than
overwritten with a placeholder — we never silently destroy data the user
might still recover.

### Lockout
After a failed unlock attempt, the dialog enforces an exponential backoff
(1s, 2s, 4s, 8s, ...) implemented with a non-blocking `QTimer`. After
5 failed attempts the application exits.

### Optional OS keyring
If the `keyring` package is installed, the password can be stored in the
OS keychain (macOS Keychain, Windows Credential Manager, libsecret on
Linux) so the user doesn't have to retype it on every launch. This is
opt-in and the keyring is never used without the package being present.

## What is NOT encrypted
- **Filenames** — entry filenames contain the date and a sequence number
  (e.g. `2024-03-15_3.txt`). The folder names and dates are visible to
  anyone with disk access.
- **Metadata** — `metadata.json` stores tags, moods, favorites, and
  attachment lists **in plaintext**. This is a deliberate trade-off so the
  UI can render folder/tag lists without unlocking. If this is
  unacceptable for your threat model, do not use tags/moods.
- **Attachment files** — files attached to an entry are copied verbatim
  into `.attachments/` and are **not** encrypted. Only the entry text
  itself is encrypted.
- **Search index** — `.search_index.json` stores token → path mappings
  in plaintext. It does not contain entry content, but it does leak which
  words appear in which entries.

## Backups
`Backup Journal` produces a zip of the entire data directory, including
the encrypted entries. The zip is **not** itself encrypted — protect it
accordingly (store it on encrypted media, etc.).
