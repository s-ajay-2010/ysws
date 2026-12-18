"""Hack Club Auth OIDC client.

Hand-rolled on top of ``httpx`` (with timeouts) and ``joserfc`` for signature
verification, because the flow needs three things the framework helpers hide:
explicit claim checks, single-use session state stored server side, and PKCE.

Nothing here trusts the browser. The authorization ``state``, OIDC ``nonce`` and
PKCE verifier live in the server-side session and are compared with
``secrets.compare_digest``; a mismatch aborts the sign-in.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from dataclasses import asdict, dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from django.conf import settings
from django.core.cache import cache
from joserfc import errors as jose_errors
from joserfc import jwt
from joserfc.jwk import KeySet

from apps.program.conf import live

logger = logging.getLogger(__name__)

_DISCOVERY_CACHE_KEY = "oidc:hackclub:discovery"
_JWKS_CACHE_PREFIX = "oidc:hackclub:jwks:"
_ALLOWED_ALGORITHMS = ("RS256", "PS256", "ES256")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class OIDCError(Exception):
    """A sign-in that must not complete. ``code`` is safe to return to clients."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class OIDCProvider:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    issuer: str


def issuer() -> str:
    return (settings.HACKCLUB_ISSUER or "").rstrip("/")


def _require_https(url: str, *, what: str) -> str:
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.netloc:
        return url
    if settings.DEBUG and parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK_HOSTS:
        return url
    raise OIDCError("provider_misconfigured", f"{what} must be an absolute https URL.")


def _discovery_url() -> str:
    return _require_https(f"{issuer()}/.well-known/openid-configuration", what="issuer")


def get_provider(*, refresh: bool = False) -> OIDCProvider:
    """Return the provider endpoints, discovering and caching them when needed."""
    authorization = settings.HACKCLUB_AUTHORIZATION_ENDPOINT
    token = settings.HACKCLUB_TOKEN_ENDPOINT
    jwks = settings.HACKCLUB_JWKS_URI
    if authorization or token or jwks:
        if not (authorization and token and jwks):
            raise OIDCError(
                "provider_misconfigured",
                "HACKCLUB_AUTHORIZATION_ENDPOINT, HACKCLUB_TOKEN_ENDPOINT and "
                "HACKCLUB_JWKS_URI must be set together.",
            )
        return OIDCProvider(
            authorization_endpoint=_require_https(authorization, what="authorization endpoint"),
            token_endpoint=_require_https(token, what="token endpoint"),
            jwks_uri=_require_https(jwks, what="JWKS URI"),
            issuer=issuer(),
        )

    if not refresh:
        cached = cache.get(_DISCOVERY_CACHE_KEY)
        if cached:
            return OIDCProvider(**cached)

    try:
        with httpx.Client(timeout=settings.HACKCLUB_TIMEOUT_SECONDS) as client:
            response = client.get(_discovery_url(), headers={"Accept": "application/json"})
            response.raise_for_status()
            document = response.json()
        provider = OIDCProvider(
            authorization_endpoint=_require_https(
                document["authorization_endpoint"], what="authorization endpoint"
            ),
            token_endpoint=_require_https(document["token_endpoint"], what="token endpoint"),
            jwks_uri=_require_https(document["jwks_uri"], what="JWKS URI"),
            issuer=issuer(),
        )
    except OIDCError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("OIDC discovery failed: %s", exc.__class__.__name__)
        raise OIDCError("provider_unavailable", "Hack Club Auth is unreachable.") from exc

    cache.set(_DISCOVERY_CACHE_KEY, asdict(provider), settings.HACKCLUB_DISCOVERY_TTL_SECONDS)
    return provider


# ---------------------------------------------------------------------------
# PKCE and single-use values
# ---------------------------------------------------------------------------
def generate_pkce_pair() -> tuple[str, str]:
    """Return ``(code_verifier, code_challenge)`` for the S256 method."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def generate_state() -> str:
    return secrets.token_urlsafe(32)


def generate_nonce() -> str:
    return secrets.token_urlsafe(32)


def build_authorization_url(*, state: str, nonce: str, code_challenge: str) -> str:
    provider = get_provider()
    parts = urlsplit(provider.authorization_endpoint)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(
        {
            "response_type": "code",
            "client_id": live.HACKCLUB_CLIENT_ID or "",
            "redirect_uri": live.HACKCLUB_REDIRECT_URI or "",
            "scope": " ".join(settings.HACKCLUB_SCOPES),
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


# ---------------------------------------------------------------------------
# Token exchange
# ---------------------------------------------------------------------------
def exchange_code(*, code: str, code_verifier: str) -> dict:
    """Swap an authorization code for tokens. Never logs the response."""
    provider = get_provider()
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": live.HACKCLUB_REDIRECT_URI or "",
        "code_verifier": code_verifier,
    }
    headers = {"Accept": "application/json"}
    auth = None
    # OAuth auth-method name, not a credential.
    if settings.HACKCLUB_TOKEN_AUTH_METHOD == "client_secret_basic":  # noqa: S105  # nosec B105
        auth = (live.HACKCLUB_CLIENT_ID or "", live.HACKCLUB_CLIENT_SECRET or "")
    else:
        payload["client_id"] = live.HACKCLUB_CLIENT_ID or ""
        payload["client_secret"] = live.HACKCLUB_CLIENT_SECRET or ""

    try:
        with httpx.Client(timeout=settings.HACKCLUB_TIMEOUT_SECONDS) as client:
            response = client.post(
                provider.token_endpoint, data=payload, headers=headers, auth=auth
            )
    except httpx.HTTPError as exc:
        logger.warning("token exchange transport error: %s", exc.__class__.__name__)
        raise OIDCError("provider_unavailable", "Hack Club Auth is unreachable.") from exc

    if response.status_code >= 400:
        # Body is not logged: it can echo the code or the client secret.
        logger.warning("token exchange rejected with status %s", response.status_code)
        raise OIDCError("token_exchange_failed", "Hack Club Auth rejected the sign-in.")

    try:
        tokens = response.json()
    except ValueError as exc:
        raise OIDCError(
            "token_exchange_failed", "Hack Club Auth returned an invalid response."
        ) from exc

    if not isinstance(tokens, dict) or not tokens.get("id_token"):
        raise OIDCError("token_exchange_failed", "Hack Club Auth returned no identity token.")
    return tokens


# ---------------------------------------------------------------------------
# ID token verification
# ---------------------------------------------------------------------------
def _load_jwks(provider: OIDCProvider, *, refresh: bool = False) -> KeySet:
    cache_key = f"{_JWKS_CACHE_PREFIX}{provider.jwks_uri}"
    if not refresh:
        cached = cache.get(cache_key)
        if cached:
            return KeySet.import_key_set(cached)

    try:
        with httpx.Client(timeout=settings.HACKCLUB_TIMEOUT_SECONDS) as client:
            response = client.get(provider.jwks_uri, headers={"Accept": "application/json"})
            response.raise_for_status()
            document = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("JWKS fetch failed: %s", exc.__class__.__name__)
        raise OIDCError(
            "provider_unavailable", "Could not load Hack Club Auth signing keys."
        ) from exc

    if not isinstance(document, dict) or not document.get("keys"):
        raise OIDCError("provider_unavailable", "Hack Club Auth returned no signing keys.")

    cache.set(cache_key, document, settings.HACKCLUB_JWKS_TTL_SECONDS)
    return KeySet.import_key_set(document)


def _decode(id_token: str, provider: OIDCProvider) -> dict:
    for refresh in (False, True):  # one retry covers a key rotation
        keys = _load_jwks(provider, refresh=refresh)
        try:
            token = jwt.decode(id_token, keys, algorithms=list(_ALLOWED_ALGORITHMS))
            return dict(token.claims)
        except jose_errors.JoseError as exc:
            expired = isinstance(exc, getattr(jose_errors, "ExpiredTokenError", ()))
            if expired:
                raise OIDCError("token_expired", "The sign-in token has expired.") from exc
            logger.info("ID token rejected: %s", exc.__class__.__name__)
    raise OIDCError("invalid_id_token", "The identity token could not be verified.")


def _claim_values(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return []


def validate_claims(claims: dict, *, nonce: str) -> dict:
    """Check issuer, audience, nonce, subject and freshness. Returns the claims."""
    expected_issuer = issuer()
    token_issuer = str(claims.get("iss") or "").rstrip("/")
    if not expected_issuer or token_issuer != expected_issuer:
        raise OIDCError("issuer_mismatch", "The identity token came from an unexpected issuer.")

    client_id = live.HACKCLUB_CLIENT_ID or ""
    audiences = _claim_values(claims.get("aud"))
    if not client_id or client_id not in audiences:
        raise OIDCError("audience_mismatch", "The identity token was not issued for this app.")
    authorized_party = claims.get("azp")
    if authorized_party is not None and str(authorized_party) != client_id:
        raise OIDCError("audience_mismatch", "The identity token was not issued for this app.")

    token_nonce = str(claims.get("nonce") or "")
    if not nonce or not token_nonce or not secrets.compare_digest(token_nonce, nonce):
        raise OIDCError(
            "nonce_mismatch", "The sign-in response did not match this browser session."
        )

    now = int(time.time())
    skew = int(settings.HACKCLUB_CLOCK_SKEW_SECONDS)
    try:
        expires_at = int(claims["exp"])
        issued_at = int(claims["iat"]) if "iat" in claims else None
    except (KeyError, TypeError, ValueError) as exc:
        raise OIDCError("invalid_id_token", "The identity token is missing timestamps.") from exc
    if expires_at + skew < now:
        raise OIDCError("token_expired", "The sign-in token has expired.")
    if issued_at is not None and issued_at - skew > now:
        raise OIDCError("invalid_id_token", "The identity token is not valid yet.")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 191:
        raise OIDCError("missing_subject", "The identity token has no usable subject.")
    return claims


def verify_id_token(id_token: str, *, nonce: str) -> dict:
    """Verify the signature, then the claims, and return the claims."""
    claims = _decode(id_token, get_provider())
    return validate_claims(claims, nonce=nonce)


def authenticate_code(*, code: str, code_verifier: str, nonce: str) -> dict:
    """Full back-channel half of the flow: exchange the code, verify the ID token."""
    tokens = exchange_code(code=code, code_verifier=code_verifier)
    return verify_id_token(tokens["id_token"], nonce=nonce)
