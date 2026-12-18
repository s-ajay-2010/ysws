"""Authentication backends.

Hack Club Auth is the only way in. There is no local password to check, so the
backend refuses every credential and only the OIDC callback can open a session.
Permission checks are inherited from Django's model backend, which the admin
needs to authorize staff.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest


class HackClubAuthBackend(ModelBackend):
    """A model backend that never checks credentials.

    ``ModelBackend.authenticate`` would accept an ``hca_id`` and a password if a
    usable one ever existed (set by an older admin, a management command or a
    hand-edited row), which would be a second, local sign-in path next to Hack
    Club Auth. Refusing here makes ``django.contrib.auth.authenticate()``
    useless, so every session starts at ``/api/v1/auth/callback``.

    ``get_user`` and the permission methods are inherited unchanged: Django
    restores ``request.user`` from the session through this backend, and the
    admin checks model permissions through it.
    """

    def authenticate(self, request: HttpRequest | None = None, **credentials: Any) -> None:
        return None
