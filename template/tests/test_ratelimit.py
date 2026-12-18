"""Shared-cache rate limits: per identity, honest 429s, fail-open on outage."""

from __future__ import annotations

import pytest
from django.core.cache import cache
from django.test import Client, RequestFactory
from rest_framework.test import APIClient

from apps.common import ratelimit


@pytest.fixture
def auth_endpoints(settings):
    settings.HACKCLUB_AUTHORIZATION_ENDPOINT = "https://auth.example.test/oauth/authorize"
    settings.HACKCLUB_TOKEN_ENDPOINT = "https://auth.example.test/oauth/token"
    settings.HACKCLUB_JWKS_URI = "https://auth.example.test/oauth/discovery/keys"
    settings.HACKCLUB_CLIENT_ID = "test-client"
    settings.HACKCLUB_REDIRECT_URI = "https://ysws.example.test/api/v1/auth/callback"
    return settings


@pytest.mark.django_db
def test_login_attempts_are_limited_per_ip(auth_endpoints):
    auth_endpoints.RATE_LIMITS = {**auth_endpoints.RATE_LIMITS, "auth_login": (2, 3600)}
    client = Client()

    assert client.get("/api/v1/auth/login").status_code == 302
    assert client.get("/api/v1/auth/login").status_code == 302
    blocked = client.get("/api/v1/auth/login")

    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert int(blocked["Retry-After"]) > 0
    assert blocked["X-RateLimit-Limit"] == "2"


@pytest.mark.django_db
def test_limits_are_per_source_ip(auth_endpoints):
    auth_endpoints.RATE_LIMITS = {**auth_endpoints.RATE_LIMITS, "auth_login": (1, 3600)}
    client = Client()

    assert client.get("/api/v1/auth/login", REMOTE_ADDR="203.0.113.1").status_code == 302
    assert client.get("/api/v1/auth/login", REMOTE_ADDR="203.0.113.1").status_code == 429
    # A different source has its own budget.
    assert client.get("/api/v1/auth/login", REMOTE_ADDR="203.0.113.2").status_code == 302


@pytest.mark.django_db
def test_authenticated_limits_are_keyed_by_user(make_user, settings):
    settings.RATE_LIMITS = {**settings.RATE_LIMITS, "me_write": (2, 3600)}
    alice = make_user()
    bob = make_user()

    api = APIClient()
    api.force_login(alice)
    assert api.patch("/api/v1/me", {"display_name": "A"}, format="json").status_code == 200
    assert api.patch("/api/v1/me", {"display_name": "AB"}, format="json").status_code == 200
    blocked = api.patch("/api/v1/me", {"display_name": "ABC"}, format="json")

    assert blocked.status_code == 429
    assert int(blocked["Retry-After"]) > 0

    # Another user is not affected by Alice's budget.
    other = APIClient()
    other.force_login(bob)
    assert other.patch("/api/v1/me", {"display_name": "B"}, format="json").status_code == 200


@pytest.mark.django_db
def test_cache_failure_allows_requests(client, monkeypatch):
    class BrokenCache:
        def add(self, *args, **kwargs):
            raise RuntimeError("cache is down")

        def incr(self, *args, **kwargs):
            raise RuntimeError("cache is down")

    monkeypatch.setattr(ratelimit, "cache", BrokenCache())
    request = RequestFactory().get("/")
    request.user = None

    result = ratelimit.check_rate_limit(request, "auth_login")
    assert result.allowed is True


@pytest.mark.django_db
def test_ip_never_appears_in_a_cache_key():
    request = RequestFactory().get("/", REMOTE_ADDR="203.0.113.42")
    request.user = None

    identity = ratelimit.identity_for(request)
    assert identity.startswith("ip:")
    assert "203.0.113.42" not in identity
    assert "203.0.113.42" not in ratelimit._cache_key("auth_login", identity)


@pytest.mark.django_db
def test_unknown_scope_is_a_programming_error():
    request = RequestFactory().get("/")
    request.user = None
    with pytest.raises(KeyError):
        ratelimit.check_rate_limit(request, "shop_oppen")


@pytest.mark.django_db
def test_counter_survives_a_cache_read(auth_endpoints):
    auth_endpoints.RATE_LIMITS = {**auth_endpoints.RATE_LIMITS, "auth_login": (1, 3600)}
    request = RequestFactory().get("/", REMOTE_ADDR="198.51.100.7")
    request.user = None

    first = ratelimit.check_rate_limit(request, "auth_login")
    cache.get("unrelated")  # a read elsewhere must not reset the counter
    second = ratelimit.check_rate_limit(request, "auth_login")

    assert first.allowed is True
    assert second.allowed is False
    assert second.retry_after > 0
