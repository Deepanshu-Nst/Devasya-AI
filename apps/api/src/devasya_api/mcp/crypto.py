"""Fernet encryption for external MCP credentials (``MCP_ENCRYPTION_KEYS``).

The setting holds one or more Fernet keys, comma separated, newest first. The first key
encrypts; every key decrypts (``MultiFernet``), so keys rotate without re-entering credentials.
``key_id`` identifies the encrypting key (a truncated SHA-256 of the key, never the key) and is
stored next to the ciphertext so an operator can tell which rows still use a retired key.

Plaintext exists only in memory, only while a connection is opened. It is never returned,
logged or traced.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from devasya_api.core.config import Settings


class EncryptionNotConfiguredError(Exception):
    """No (valid) ``MCP_ENCRYPTION_KEYS``: credentials cannot be stored or read."""


class CredentialDecryptionError(Exception):
    """The stored ciphertext does not decrypt with any configured key."""


def key_id_for(key: str | bytes) -> str:
    raw = key.encode() if isinstance(key, str) else key
    return "k" + hashlib.sha256(raw).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class CredentialCipher:
    _multi: MultiFernet
    current_key_id: str
    key_ids: frozenset[str]

    def encrypt(self, plaintext: str) -> tuple[bytes, str]:
        return self._multi.encrypt(plaintext.encode()), self.current_key_id

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._multi.decrypt(bytes(ciphertext)).decode()
        except (InvalidToken, UnicodeDecodeError):
            raise CredentialDecryptionError from None


def build_cipher(settings: Settings) -> CredentialCipher:
    """Build the cipher from settings; raises ``EncryptionNotConfiguredError`` when unusable."""
    secret = settings.mcp_encryption_keys
    raw = secret.get_secret_value() if secret is not None else ""
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise EncryptionNotConfiguredError
    try:
        fernets = [Fernet(k.encode()) for k in keys]
    except (ValueError, TypeError):
        raise EncryptionNotConfiguredError from None
    ids = [key_id_for(k) for k in keys]
    return CredentialCipher(MultiFernet(fernets), ids[0], frozenset(ids))
