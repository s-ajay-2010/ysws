"""Role and account-state changes.

Every mutation here locks the target row, checks the actor, and writes an audit
event in the same transaction, so a role can never change without a record of
who changed it.
"""

from __future__ import annotations

import copy
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q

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


class TooFewReviewers(PermissionDenied):
    """The change would leave fewer reviewers than the pipeline's review stages."""


def reviewers_needed() -> int:
    """One person per review stage (each review stage needs a different reviewer)."""
    from django.conf import settings

    reviews = settings.YSWS.reviews
    return len(reviews.keys_of_kind("review")) if reviews.mode == "own" else 0


# The fields that decide whether someone can review (``User.can_review`` on
# an active account). Every check of the reviewer floor reads them from here.
REVIEW_FIELDS = ("is_reviewer", "role", "is_superuser", "is_active")


def review_state(user: User) -> dict[str, Any]:
    return {field: getattr(user, field) for field in REVIEW_FIELDS}


def _reviews(user: User) -> bool:
    return user.is_active and user.can_review


def ensure_reviewers_left(target: User, **after: Any) -> None:
    """Refuse a change to ``target`` that takes away their reviewing when the
    others alone couldn't staff every review stage.

    ``after`` holds the new values of any of ``REVIEW_FIELDS``; pass all of a
    change at once so it's judged as a whole. Bans aren't checked: a ban always
    goes through, so an admin can stop someone at once. Call inside the
    transaction that makes the change; the other reviewers' rows are locked so
    two removals can't race past it.
    """
    needed = reviewers_needed()
    if not needed or target.is_banned:
        return
    future = copy.copy(target)
    for field, value in after.items():
        setattr(future, field, value)
    if not _reviews(target) or _reviews(future):
        return
    others = list(
        User.objects.select_for_update()
        .filter(Q(is_reviewer=True) | Q(role=UserRole.ADMIN) | Q(is_superuser=True))
        .filter(is_active=True, is_banned=False)
        .exclude(pk=target.pk)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if len(others) < needed:
        raise TooFewReviewers(
            f"The review pipeline has {needed} review stages, each needing a different "
            f"reviewer, and only {len(others)} other reviewer"
            f"{'' if len(others) == 1 else 's'} would be left. Add a reviewer first."
        )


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
    floor_checked: bool = False,
) -> User:
    """Change ``target``'s role. ``actor=None`` means the system (migrations, CLI).
    ``floor_checked``: the caller already ran ``ensure_reviewers_left`` on the
    whole change (several fields at once)."""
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

        if not floor_checked:
            ensure_reviewers_left(locked, role=new_role)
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
    floor_checked: bool = False,
) -> User:
    """Grant or take away the reviewer flag. Admins may flag themselves.
    ``floor_checked``: as for ``set_role``."""
    if actor is not None and not actor.is_admin_role:
        raise PermissionDenied("Only admins can change who reviews.")
    _require_tier(actor, target)

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=target.pk)
        if locked.is_reviewer == is_reviewer:
            return locked
        if not floor_checked:
            ensure_reviewers_left(locked, is_reviewer=is_reviewer)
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
