"""Random tokens, their digests, the secret files and the TOTP secret's
encryption.

Invariant: nothing here touches the database or logs a value. Every random
token, code and link is stored as its SHA-256 (they are high-entropy, so a slow
hash adds nothing; emailed codes are low-entropy but live minutes and allow a
few tries). The TOTP secret is encrypted with a key that lives in a file and
never in the database, so a copy of the database can't produce codes.
"""

import base64
import hashlib
import hmac
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from auth import settings


def digest(text):
    """SHA-256 of a random token, code or link: what the database keeps."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_token():
    """256 random bits, URL-safe (43 characters)."""
    return secrets.token_urlsafe(32)


def same(a, b):
    """Constant-time comparison of two strings. Bytes, so a non-ASCII value is
    a mismatch rather than a TypeError."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def load_or_create_secret(path):
    """A secret file's contents; created (32 random bytes as hex, mode 600,
    parent directory too) when missing, reused when present so the secret
    survives restarts and reloads."""
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # O_EXCL with the mode in the same call: the file is never readable by
        # anyone else, not even for an instant.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    with open(path, encoding="utf-8") as fh:
        # Stripped so an editor's trailing newline doesn't change the secret.
        secret = fh.read().strip()
    if not secret:
        # An empty secret would let an empty bearer token in.
        raise ValueError(f"secret file {path} is empty: delete it to get a new secret")
    return secret


def load_key(path):
    """The 32-byte key the TOTP secrets are encrypted with."""
    key = bytes.fromhex(load_or_create_secret(path))
    if len(key) != 32:
        raise ValueError(f"secret key file {path} must hold 32 bytes as hex")
    return key


def encrypt(key, text, aad=None):
    """`aad` binds the ciphertext to what it is for (the default is the TOTP
    secret's): a value sealed for one purpose, or for one account's row, fails to
    open when copied into another."""
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(key).encrypt(nonce, text.encode("utf-8"),
                                 settings.TOTP_AAD if aad is None else aad)
    return base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt(key, token, aad=None):
    """Raises cryptography's InvalidTag when this key (or this `aad`) didn't seal it."""
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    return AESGCM(key).decrypt(raw[:12], raw[12:],
                               settings.TOTP_AAD if aad is None else aad).decode("utf-8")
