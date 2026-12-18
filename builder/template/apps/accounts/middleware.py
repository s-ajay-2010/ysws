"""Session hygiene for accounts."""

from __future__ import annotations

from django.contrib.auth import logout
from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.accounts.sessions import IMPERSONATOR_ID_KEY


def _impersonator_still_admin(request: HttpRequest) -> bool:
    """An impersonation lasts only while the admin behind it is still an admin.

    Banning, disabling or demoting the admin ends it, so a removed admin can't
    keep acting as a participant from a session opened earlier.
    """
    impersonator_id = request.session.get(IMPERSONATOR_ID_KEY)
    if not impersonator_id:
        return True
    from apps.accounts.models import User

    original = User.objects.filter(pk=impersonator_id).first()
    return original is not None and original.can_access and original.is_admin_role


class DeactivatedUserMiddleware:
    """End the session of a user who was banned or disabled mid-session.

    A ban deletes stored sessions, but this closes the remaining window (a
    session written by another worker a moment earlier, a Redis deployment that
    cannot enumerate sessions). It runs after authentication, so a request that
    arrives with a banned user's cookie is rejected rather than served.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and (not user.can_access or not _impersonator_still_admin(request))
        ):
            logout(request)
            if request.path.startswith("/api/"):
                return JsonResponse(
                    {
                        "detail": "This account is banned or disabled.",
                        "code": "account_disabled",
                    },
                    status=403,
                )
        return self.get_response(request)
