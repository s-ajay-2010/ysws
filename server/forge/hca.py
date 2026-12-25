"""Sign in to the builder with Hack Club Auth (OpenID Connect).

Authorization code flow with PKCE (S256), ``state`` and ``nonce``. The ID token
is verified against the provider's published keys (issuer, audience, nonce,
expiry) before anyone is signed in.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from urllib.parse import urlencode

import httpx
from django.conf import settings
from django.core.cache import cache
from joserfc import errors as jose_errors
from joserfc import jwt
from joserfc.jwk import KeySet

logger = logging.getLogger(__name__)
ALGORITHMS = ["RS256", "ES256", "PS256"]


class AuthError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def enabled() -> bool:
    return bool(settings.HACKCLUB_CLIENT_ID and settings.HACKCLUB_CLIENT_SECRET)


def _issuer() -> str:
    return settings.HACKCLUB_ISSUER.rstrip("/")


def provider() -> dict:
    cached = cache.get("hca:discovery")
    if cached:
        return cached
    try:
        response = httpx.get(f"{_issuer()}/.well-known/openid-configuration", timeout=8)
        response.raise_for_status()
        document = response.json()
        found = {k: document[k] for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise AuthError("provider_unavailable", "Hack Club Auth isn't answering.") from exc
    cache.set("hca:discovery", found, 3600)
    return found


def _keys(refresh: bool = False) -> KeySet:
    document = None if refresh else cache.get("hca:jwks")
    if document is None:
        try:
            response = httpx.get(provider()["jwks_uri"], timeout=8)
            response.raise_for_status()
            document = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AuthError("provider_unavailable", "Hack Club Auth isn't answering.") from exc
        cache.set("hca:jwks", document, 300)
    return KeySet.import_key_set(document)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(*, redirect_uri: str, state: str, nonce: str, challenge: str) -> str:
    query = {
        "response_type": "code",
        "client_id": settings.HACKCLUB_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "scope": " ".join(settings.HACKCLUB_SCOPES),
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{provider()['authorization_endpoint']}?{urlencode(query)}"


def _verify(id_token: str, nonce: str) -> dict:
    claims = None
    for refresh in (False, True):  # one retry covers a key rotation
        try:
            claims = dict(jwt.decode(id_token, _keys(refresh), algorithms=ALGORITHMS).claims)
            break
        except jose_errors.JoseError:
            continue
    if claims is None:
        raise AuthError("invalid_id_token", "Hack Club Auth's answer couldn't be verified.")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    now = int(time.time())
    if str(claims.get("iss") or "").rstrip("/") != _issuer():
        raise AuthError("issuer_mismatch", "The sign-in came from the wrong place.")
    if settings.HACKCLUB_CLIENT_ID not in audiences:
        raise AuthError("audience_mismatch", "The sign-in wasn't meant for this site.")
    azp = claims.get("azp")
    if (len(audiences) > 1 or azp is not None) and azp != settings.HACKCLUB_CLIENT_ID:
        raise AuthError("audience_mismatch", "The sign-in wasn't meant for this site.")
    if not secrets.compare_digest(str(claims.get("nonce") or ""), nonce or "-"):
        raise AuthError("nonce_mismatch", "The sign-in didn't match this browser. Try again.")
    if int(claims.get("exp") or 0) + 60 < now:
        raise AuthError("token_expired", "The sign-in expired. Try again.")
    if not str(claims.get("sub") or "").strip():
        raise AuthError("missing_subject", "Hack Club Auth didn't say who you are.")
    return claims


def complete(*, code: str, verifier: str, nonce: str, redirect_uri: str) -> dict:
    """Exchange the code and return the verified claims."""
    try:
        response = httpx.post(
            provider()["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "client_id": settings.HACKCLUB_CLIENT_ID,
                "client_secret": settings.HACKCLUB_CLIENT_SECRET,
            },
            headers={"Accept": "application/json"},
            timeout=10,
        )
    except httpx.HTTPError as exc:
        raise AuthError("provider_unavailable", "Hack Club Auth isn't answering.") from exc
    try:
        id_token = response.json().get("id_token") if response.status_code == 200 else None
    except ValueError:
        id_token = None
    if not id_token:
        logger.warning("hca token exchange failed: %s", response.status_code)
        raise AuthError("exchange_failed", "Hack Club Auth refused the sign-in. Try again.")
    return _verify(id_token, nonce)


def claim(claims: dict, *names: str) -> str:
    """The first non-empty claim among ``names`` (HCA nests some under objects)."""
    for name in names:
        value = claims.get(name)
        if isinstance(value, dict):
            value = value.get("id") or value.get("value")
        if value:
            return str(value)[:200]
    return ""
