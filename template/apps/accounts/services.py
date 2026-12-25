"""Account services: turning verified OIDC claims into a user."""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import ACCOUNT_CREATED, ACCOUNT_UPDATED, record_audit
from apps.common.log_context import get_request_id

logger = logging.getLogger(__name__)


def _claim_text(claims: dict, *names: str) -> str:
    for name in names:
        value = claims.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# OIDC ``address`` claim keys (Hack Club Auth follows the standard shape).
_ADDRESS_CLAIM_FIELDS = (
    ("street_address", "address_street"),
    ("locality", "address_city"),
    ("region", "address_region"),
    ("postal_code", "address_postal_code"),
    ("country", "address_country"),
)


def _claim_address(claims: dict) -> dict[str, str]:
    """Map the OIDC ``address`` claim onto the account's address fields.

    The claim only arrives when the ``address`` scope is granted, so a missing
    or street-less claim means "not shared this time", never "erase it".
    """
    claim = claims.get("address")
    if not isinstance(claim, dict):
        return {}
    address = {field: _claim_text(claim, name) for name, field in _ADDRESS_CLAIM_FIELDS}
    if not address["address_street"]:
        return {}
    return address


def is_eligible(claims: dict) -> bool:
    """Map HCA's verification status onto the ship-eligibility flag."""
    status = _claim_text(claims, "verification_status").lower()
    allowed = {value.lower() for value in settings.HACKCLUB_ELIGIBLE_STATUSES}
    return status in allowed


def sync_user_from_claims(claims: dict, *, request=None) -> tuple[User, bool]:
    """Create or refresh the local user for a verified identity.

    Identity is the ``sub`` claim; profile fields are only ever updated from the
    identity provider, never from request data. Returns ``(user, created)``.
    """
    subject = str(claims["sub"])
    email = _claim_text(claims, "email").lower() or None
    if claims.get("email_verified") is False:
        # An address the identity provider says is unproven can't stand for
        # this person: it would grant listed-reviewer access and NDA clearance.
        email = None
    display_name = _claim_text(claims, "name", "preferred_username")[:150]
    slack_id = _claim_text(claims, "slack_id") or None
    verification_status = _claim_text(claims, "verification_status")[:32]
    eligible = is_eligible(claims)
    address = _claim_address(claims)

    with transaction.atomic():
        user = User.objects.select_for_update().filter(hca_id=subject).first()
        created = user is None

        if created:
            # A recycled/changed address must not block sign-in, but it also
            # must not steal another account's email.
            if email and User.objects.filter(email=email).exists():
                logger.warning("HCA email already belongs to another account; dropping it")
                email = None
            if slack_id and User.objects.filter(slack_id=slack_id).exists():
                logger.warning("HCA slack_id already belongs to another account; dropping it")
                slack_id = None
            user = User.objects.create_user(
                subject,
                email=email,
                display_name=display_name,
                slack_id=slack_id,
                verification_status=verification_status,
                is_eligible=eligible,
                **address,
            )
            record_audit(
                ACCOUNT_CREATED,
                actor=user if request is not None else None,
                request=request,
                target=user,
                metadata={"source": "hackclub_auth"},
                source=AuditEvent.Source.WEB if request else AuditEvent.Source.SYSTEM,
            )
            return user, True

        updates: dict[str, object] = {}
        for field, new_value in (
            ("email", email),
            ("display_name", display_name),
            ("slack_id", slack_id),
            ("verification_status", verification_status),
            *address.items(),
        ):
            current = getattr(user, field)
            # Profile data is authoritative at HCA, but a missing claim means
            # "not granted this scope", not "erase what we have".
            if new_value is None or new_value == "":
                continue
            if current == new_value:
                continue
            if (
                field in ("email", "slack_id")
                and User.objects.filter(**{field: new_value}).exclude(pk=user.pk).exists()
            ):
                # Unique columns: taking another account's value would fail the
                # whole sign-in, so keep what this account has.
                logger.warning("HCA %s already belongs to another account; not updating", field)
                continue
            updates[field] = new_value
        if user.is_eligible != eligible:
            updates["is_eligible"] = eligible

        if updates:
            for field, value in updates.items():
                setattr(user, field, value)
            user.save(update_fields=[*updates.keys()])
            record_audit(
                ACCOUNT_UPDATED,
                actor=user,
                request=request,
                target=user,
                metadata={"fields": sorted(updates), "request_id": get_request_id()},
            )
        return user, False


def grant_listed_reviewer(user: User, *, request=None) -> bool:
    """Flag ``user`` as a reviewer if ysws.json lists them (``reviews.reviewers``).

    Only once: if an admin has ever changed this account's reviewer flag, their
    choice stands and the list is not applied again.
    """
    from django.conf import settings

    from apps.accounts.roles import set_reviewer
    from apps.audit.models import AuditEvent
    from apps.audit.services import ACCOUNT_REVIEWER_CHANGED, has_audit_event

    listed = settings.YSWS.reviews.reviewers or ()
    if user.is_reviewer or not listed:
        return False
    ids = {v for v in (user.slack_id, (user.email or "").lower()) if v}
    if not ids & set(listed):
        return False
    if has_audit_event(ACCOUNT_REVIEWER_CHANGED, user):
        return False
    set_reviewer(
        actor=None,
        target=user,
        is_reviewer=True,
        reason="listed in ysws.json (reviews.reviewers)",
        source=AuditEvent.Source.SYSTEM,
        request=request,
    )
    user.is_reviewer = True
    return True
