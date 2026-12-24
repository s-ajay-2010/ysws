"""Audit log writers.

Call sites stay one line: ``record_audit(AUTH_LOGIN_SUCCEEDED, actor=user, request=request)``.

Two rules the writers enforce:

* metadata can never carry credentials - a key that looks like a secret raises,
  so a careless ``{"access_token": ...}`` fails in tests instead of leaking;
* ``record_audit`` raises if it cannot write (inside the caller's transaction),
  while ``try_record_audit`` logs and continues. Success paths use the strict
  form so an action cannot silently happen without its audit trail; failure
  paths (a bad OAuth state, for example) use the tolerant form so a broken audit
  table never turns a 400 into a 500.
"""

from __future__ import annotations

import logging
from typing import Any

from django.db import models

from apps.audit.models import AuditEvent
from apps.common.log_context import get_request_id
from apps.common.request import client_ip, user_agent

logger = logging.getLogger(__name__)

# -- action names -----------------------------------------------------------
# Authentication
AUTH_LOGIN_SUCCEEDED = "auth.login_succeeded"
AUTH_LOGIN_FAILED = "auth.login_failed"
AUTH_SIGNUP_BLOCKED = "auth.signup_blocked"
AUTH_LOGOUT = "auth.logout"
# Accounts
ACCOUNT_CREATED = "account.created"
ACCOUNT_UPDATED = "account.updated"
ACCOUNT_ROLE_CHANGED = "account.role_changed"
ACCOUNT_REVIEWER_CHANGED = "account.reviewer_changed"
ACCOUNT_BANNED = "account.banned"
ACCOUNT_UNBANNED = "account.unbanned"
# Hackatime linking
HACKATIME_CONNECTED = "hackatime.connected"
HACKATIME_DISCONNECTED = "hackatime.disconnected"
HACKATIME_CONNECTION_FAILED = "hackatime.connection_failed"
HACKATIME_RELEASED = "hackatime.released"
# Reviews
REVIEW_SUBMITTED = "review.submitted"
REVIEW_DECIDED = "review.decided"
# Shop
ORDER_PLACED = "shop.order_placed"
ORDER_FULFILLED = "shop.order_fulfilled"
ORDER_CANCELLED = "shop.order_cancelled"
ORDER_REFUNDED = "shop.order_refunded"
SHOP_ITEM_SAVED = "shop.item_saved"
SHOP_ITEM_DELETED = "shop.item_deleted"
# Ledger
LEDGER_ADJUSTED = "ledger.adjusted"

_SECRET_KEY_MARKERS = ("token", "secret", "password", "authorization", "cookie", "code_verifier")


class UnsafeAuditMetadata(ValueError):
    """Raised when metadata looks like it contains a credential."""


def _assert_safe_metadata(metadata: dict[str, Any]) -> None:
    for key in metadata:
        lowered = key.lower()
        if any(marker in lowered for marker in _SECRET_KEY_MARKERS):
            raise UnsafeAuditMetadata(
                f"refusing to audit metadata key {key!r}: it looks like a credential"
            )


def _impersonator_id(request: Any | None) -> int | None:
    session = getattr(request, "session", None) if request is not None else None
    if session is None:
        return None
    try:
        value = session.get("impersonator_id")
    except Exception:  # pragma: no cover - a session backend that cannot be read
        return None
    return int(value) if value else None


def _target_fields(target: models.Model | None) -> tuple[str, str]:
    if target is None:
        return "", ""
    meta = target._meta
    return f"{meta.app_label}.{meta.model_name}", str(target.pk)


def has_audit_event(action: str, target: models.Model) -> bool:
    """Has ``action`` ever been recorded against ``target``?"""
    target_type, target_id = _target_fields(target)
    return AuditEvent.objects.filter(
        action=action, target_type=target_type, target_id=target_id
    ).exists()


def record_audit(
    action: str,
    *,
    actor: models.Model | None = None,
    request: Any | None = None,
    target: models.Model | None = None,
    metadata: dict[str, Any] | None = None,
    source: str = AuditEvent.Source.WEB,
) -> AuditEvent:
    """Write one audit row. Raises if the write fails."""
    metadata = dict(metadata or {})
    _assert_safe_metadata(metadata)
    # While an admin impersonates someone, the actor is the impersonated
    # account; keep who was really at the keyboard.
    impersonator = _impersonator_id(request)
    if impersonator is not None:
        metadata.setdefault("impersonated_by", impersonator)

    target_type, target_id = _target_fields(target)
    actor_role = getattr(actor, "role", "") or ""
    request_id = getattr(request, "request_id", None) or get_request_id()

    if request is not None:
        ip = client_ip(request)
        agent = user_agent(request)
        request_id = getattr(request, "request_id", None) or request_id
    else:
        ip, agent = None, ""

    event = AuditEvent(
        action=action,
        source=source,
        actor=actor if getattr(actor, "pk", None) else None,
        actor_role=actor_role,
        target_type=target_type,
        target_id=target_id,
        request_id=request_id if request_id != "-" else "",
        ip_address=ip,
        user_agent=agent,
        metadata=metadata,
    )
    event.save()
    return event


def try_record_audit(action: str, **kwargs: Any) -> AuditEvent | None:
    """Best-effort audit write for failure paths; never raises."""
    try:
        return record_audit(action, **kwargs)
    except Exception:  # pragma: no cover - depends on a broken audit table
        logger.exception("audit write failed", extra={"action": action})
        return None
