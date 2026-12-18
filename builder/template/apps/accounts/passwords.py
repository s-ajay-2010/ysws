"""Refuse every local password.

Django keeps password-writing paths even when a project does not sign people in
with one: ``manage.py changepassword`` and ``createsuperuser``'s interactive
prompt both run the password through ``validate_password``. Hack Club Auth is the
only way in here and ``HackClubAuthBackend`` refuses every credential check, so
this validator makes those paths fail loudly with the reason instead of hashing a
password nobody could ever use.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError


class NoLocalPasswords:
    """A validator that rejects any password offered to Django."""

    def __init__(self, **options: object) -> None:
        pass

    def validate(self, password: str, user=None) -> None:
        raise ValidationError(
            "Passwords are not used: sign-in is Hack Club Auth only. Set the "
            "account's hca_id (the OIDC 'sub' claim) and sign in at "
            "/api/v1/auth/login.",
            code="no_local_passwords",
        )

    def get_help_text(self) -> str:
        return "Passwords are not used: sign-in is Hack Club Auth only."
