"""Force-logout helpers.

Sessions live in the database (or Redis), so a ban must be able to find and drop
the affected rows instead of waiting for the user's next request. The session
engine is treated as a black box: we read every stored session through the
configured backend and delete the ones belonging to the user.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone

logger = logging.getLogger(__name__)

# The decoded session payload keeps Django's auth keys; these are the ones that
# identify the logged-in user without importing private session internals.
_AUTH_USER_ID_KEY = "_auth_user_id"
# Set while an admin is signed in as a participant (see ImpersonateView).
IMPERSONATOR_ID_KEY = "impersonator_id"


def revoke_user_sessions(user, *, keep_session_key: str | None = None) -> int:
    """Delete every stored session for ``user``. Returns how many were dropped.

    That includes sessions where ``user`` is impersonating someone else: a
    banned admin must not keep acting as a participant.
    """
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        # Redis/cache backends cannot be enumerated safely; the middleware
        # still rejects the session on its next use.
        logger.info("session revocation skipped for non-database session engine")
        return 0

    user_id = str(user.pk)
    removed = 0
    for session in Session.objects.filter(expire_date__gte=timezone.now()).iterator():
        if keep_session_key and session.session_key == keep_session_key:
            continue
        try:
            data = session.get_decoded()
        except Exception:  # pragma: no cover - corrupt/rotated session payloads
            logger.warning("could not decode a session row; skipping")
            continue
        if user_id in (str(data.get(_AUTH_USER_ID_KEY)), str(data.get(IMPERSONATOR_ID_KEY))):
            session.delete()
            removed += 1
    return removed
