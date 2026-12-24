"""Linking, unlinking and syncing a user's Hackatime account."""

from __future__ import annotations

import logging
import secrets

from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.accounts.oauth import generate_pkce_pair, generate_state
from apps.audit.services import (
    HACKATIME_CONNECTED,
    HACKATIME_DISCONNECTED,
    HACKATIME_RELEASED,
    record_audit,
)
from apps.hackatime import client
from apps.hackatime.models import HackatimeAccount
from apps.program.conf import live

logger = logging.getLogger(__name__)

# Single-use values, stored server side for the length of one link attempt.
SESSION_STATE = "hackatime.state"
SESSION_VERIFIER = "hackatime.verifier"


class StateMismatch(Exception):
    """The callback does not belong to the link attempt this session started."""


class IdentityInUse(Exception):
    """Another account already has this Hackatime account linked."""


class NotLinked(Exception):
    """The user has no usable Hackatime account."""


def start_connection(*, request) -> str:
    """Store a single-use state/verifier pair and return the consent URL."""
    verifier, challenge = generate_pkce_pair()
    state = generate_state()
    request.session[SESSION_STATE] = state
    request.session[SESSION_VERIFIER] = verifier
    return client.authorization_url(
        redirect_uri=live.HACKATIME_REDIRECT_URI or "",
        state=state,
        code_challenge=challenge,
    )


def complete_connection(*, user: User, code: str, state: str, request) -> HackatimeAccount:
    """Exchange ``code`` for a token and store the linked account."""
    expected = request.session.pop(SESSION_STATE, "")
    verifier = request.session.pop(SESSION_VERIFIER, "")
    if not expected or not state or not secrets.compare_digest(state, expected):
        raise StateMismatch

    tokens = client.exchange_code(
        code=code,
        redirect_uri=live.HACKATIME_REDIRECT_URI or "",
        code_verifier=verifier or None,
    )
    profile = client.fetch_profile(tokens.access_token)

    hackatime_id = str(profile.get("id") or "")
    try:
        with transaction.atomic():
            account = _store_connection(
                user=user, hackatime_id=hackatime_id, tokens=tokens, profile=profile
            )
            record_audit(
                HACKATIME_CONNECTED,
                actor=user,
                request=request,
                target=user,
                metadata={
                    "hackatime_user_id": account.hackatime_user_id,
                    "scopes": account.scopes,
                },
            )
    except IntegrityError as exc:
        # Two callbacks for the same identity raced past the check below.
        raise IdentityInUse from exc
    return account


def _store_connection(*, user: User, hackatime_id: str, tokens, profile: dict) -> HackatimeAccount:
    # One Hackatime account backs one account: link uniqueness is per user,
    # so a shared identity could ship the same hours twice. Disconnecting
    # keeps the identity on the row, so it stays claimed.
    if (
        hackatime_id
        and HackatimeAccount.objects.filter(hackatime_user_id=hackatime_id)
        .exclude(user=user)
        .exists()
    ):
        raise IdentityInUse
    account, _ = HackatimeAccount.objects.select_for_update().get_or_create(user=user)
    if account.hackatime_user_id and hackatime_id and hackatime_id != account.hackatime_user_id:
        # Swapping identities would free the old one for another account.
        # An admin can release it (Django admin) when a change is genuine.
        raise IdentityInUse
    account.hackatime_user_id = hackatime_id or account.hackatime_user_id
    account.access_token = tokens.access_token
    account.scopes = tokens.scope
    account.github_username = str(profile.get("github_username") or account.github_username)
    account.slack_id = str(profile.get("slack_id") or account.slack_id)
    trust = profile.get("trust_factor")
    if isinstance(trust, dict):
        account.trust_level = str(trust.get("trust_level") or account.trust_level)
    account.save()
    return account


def disconnect(*, user: User, request=None) -> None:
    """Drop the token but keep the identity, so no other account can claim it."""
    updated = (
        HackatimeAccount.objects.filter(user=user)
        .exclude(access_token="")  # nosec B106
        .update(access_token="", scopes="")  # nosec B106
    )
    if not updated:
        return
    record_audit(HACKATIME_DISCONNECTED, actor=user, request=request, target=user)


def release_identity(*, account: HackatimeAccount, actor: User, request=None) -> None:
    """Admin only: forget a linked identity so another account can link it."""
    old = account.hackatime_user_id
    HackatimeAccount.objects.filter(pk=account.pk).delete()
    record_audit(
        HACKATIME_RELEASED,
        actor=actor,
        request=request,
        target=account.user,
        metadata={"hackatime_user_id": old},
    )


def list_projects(*, user: User) -> list[client.HackatimeProject]:
    """The user's Hackatime projects with time since ``HACKATIME_START_DATE``.

    Raises ``NotLinked`` without a usable account and ``HackatimeError`` when
    Hackatime cannot be reached.
    """
    account = HackatimeAccount.objects.filter(user=user).first()
    if account is None or not account.access_token:
        raise NotLinked("No Hackatime account is linked.")
    return client.list_projects(account.access_token, since=live.HACKATIME_START_DATE)


def sync_stats(*, user: User) -> dict[str, object]:
    """Return the linked account's Hackatime statistics."""
    account = HackatimeAccount.objects.filter(user=user).first()
    if account is None or not account.access_token:
        raise NotLinked("No Hackatime account is linked.")
    if not account.hackatime_user_id:
        raise NotLinked("The linked account has no Hackatime user id; link it again.")

    since = live.HACKATIME_START_DATE
    stats = client.fetch_stats(account.access_token, account.hackatime_user_id, since=since)
    projects = [
        str(project["name"])
        for project in client.fetch_projects(account.access_token, since=since)
        if project.get("name")
    ]
    return {
        "languages": stats.languages,
        "total_seconds": stats.total_seconds,
        "projects": projects,
    }
