"""Encrypted model fields.

Values are encrypted with ``MultiFernet`` (first key encrypts, all keys
decrypt) using ``settings.FIELD_ENCRYPTION_KEYS``. The database only ever
stores ciphertext; the Python side sees plaintext.
"""

from __future__ import annotations

from django.db import models

from apps.common.crypto import decrypt, encrypt


class EncryptedTextField(models.TextField):
    """A ``TextField`` whose contents are encrypted at rest."""

    def from_db_value(self, value, expression, connection):
        if value is None or value == "":
            return value
        return decrypt(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == "":
            return value
        return encrypt(value)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        path = "apps.common.fields.EncryptedTextField"
        return name, path, args, kwargs
