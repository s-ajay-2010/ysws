"""Encryption at rest with MultiFernet.

``settings.FIELD_ENCRYPTION_KEYS`` is a list of urlsafe base64-encoded 32-byte
keys. The first key encrypts; every key can decrypt, so a new key can be rotated
in without losing the ability to read existing rows.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _fernet(keys: tuple[str, ...]) -> MultiFernet:
    return MultiFernet([Fernet(key.encode("ascii")) for key in keys])


def _configured() -> MultiFernet:
    keys = tuple(getattr(settings, "FIELD_ENCRYPTION_KEYS", None) or ())
    if not keys:
        raise RuntimeError("FIELD_ENCRYPTION_KEYS is not configured")
    return _fernet(keys)


def encrypt(value: str) -> str:
    """Return ``value`` as ciphertext. Empty values are stored unchanged."""
    if not value:
        return ""
    return _configured().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(value: str) -> str:
    """Return the plaintext of ``value``. Raises ``ValueError`` if no key fits."""
    if not value:
        return ""
    try:
        return _configured().decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        logger.warning("field decryption failed")
        raise ValueError("could not decrypt value") from exc
