"""Role and account-state changes.

Every mutation here locks the target row, checks the actor, and writes an audit
event in the same transaction, so a role can never change without a record of
who changed it.
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.accounts.models import User, UserRole
from apps.audit.models import AuditEvent
from apps.audit.services import (
    ACCOUNT_BANNED,
    ACCOUNT_REVIEWER_CHANGED,
    ACCOUNT_ROLE_CHANGED,
    ACCOUNT_UNBANNED,
    record_audit,
)


class CannotChangeOwnRole(PermissionDenied):
    """An admin cannot change their own role (lockout protection)."""


def _require_tier(actor: User | None, target: User) -> None:
    """Only a superuser may change a superuser's account state.

    The panel refuses this too, but the rule lives here so the API and any
    other caller can't get round it.
    """
    if actor is not None and target.is_superuser and not actor.is_superuser:
        raise PermissionDenied("Only a superuser can change a superuser.")


def set_role(
    *,
    actor: User | None,
    target: User,
    role: str,
    reason: str = "",
    source: str = AuditEvent.Source.WEB,
    request: Any | None = None,
) -> User:
    """Change ``target``'s role. ``actor=None`` means the system (migrations, CLI)."""
    new_role = UserRole(role)
    if actor is not None and not actor.is_admin_role:
        raise PermissionDenied("Only admins can change roles.")
    if actor is not None and actor.pk == target.pk:
        raise CannotChangeOwnRole("Admins cannot change their own role.")
    _require_tier(actor, target)

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        previous = locked.role
        if previous == new_role:
            return locked

        locked.role = new_role
        # The admin role carries Django admin access; users do not.
        locked.is_staff = new_role == UserRole.ADMIN or locked.is_superuser
        locked.save(update_fields=["role", "is_staff"])

        record_audit(
            ACCOUNT_ROLE_CHANGED,
            actor=actor,
            request=request,
            target=locked,
            metadata={"from": previous, "to": str(new_role), "reason": reason},
            source=source,
        )
    return locked


def set_reviewer(
    *,
    actor: User | None,
    target: User,
    is_reviewer: bool,
    reason: str = "",
    source: str = AuditEvent.Source.WEB,
    request: Any | None = None,
) -> User:
    """Grant or take away the reviewer flag. Admins may flag themselves."""
    if actor is not None and not actor.is_admin_role:
        raise PermissionDenied("Only admins can change who reviews.")
    _require_tier(actor, target)

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        if locked.is_reviewer == is_reviewer:
            return locked
        locked.is_reviewer = is_reviewer
        locked.save(update_fields=["is_reviewer"])
        record_audit(
            ACCOUNT_REVIEWER_CHANGED,
            actor=actor,
            request=request,
            target=locked,
            metadata={"from": not is_reviewer, "to": is_reviewer, "reason": reason},
            source=source,
        )
    return locked


def ban_user(
    *,
    actor: User | None,
    target: User,
    reason: str,
    source: str = AuditEvent.Source.WEB,
    request: Any | None = None,
) -> User:
    """Ban an account and drop its sessions immediately."""
    if not reason.strip():
        raise ValueError("A ban reason is required.")
    if actor is not None and not actor.is_admin_role:
        raise PermissionDenied("Only admins can ban users.")
    if actor is not None and actor.pk == target.pk:
        raise PermissionDenied("Admins cannot ban themselves.")
    _require_tier(actor, target)

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        if locked.is_banned:
            return locked
        locked.is_banned = True
        locked.banned_reason = reason.strip()[:300]
        locked.save(update_fields=["is_banned", "banned_reason"])
        record_audit(
            ACCOUNT_BANNED,
            actor=actor,
            request=request,
            target=locked,
            metadata={"reason": locked.banned_reason},
            source=source,
        )

    # Outside the row lock: the session table is unrelated to this row.
    from apps.accounts.sessions import revoke_user_sessions

    revoke_user_sessions(locked)
    return locked


def unban_user(
    *,
    actor: User | None,
    target: User,
    reason: str = "",
    source: str = AuditEvent.Source.WEB,
    request: Any | None = None,
) -> User:
    if actor is not None and not actor.is_admin_role:
        raise PermissionDenied("Only admins can unban users.")
    _require_tier(actor, target)

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        if not locked.is_banned:
            return locked
        locked.is_banned = False
        locked.banned_reason = ""
        locked.save(update_fields=["is_banned", "banned_reason"])
        record_audit(
            ACCOUNT_UNBANNED,
            actor=actor,
            request=request,
            target=locked,
            metadata={"reason": reason},
            source=source,
        )
    return locked
