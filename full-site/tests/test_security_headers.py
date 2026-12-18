"""Security headers and cookie defaults."""

from __future__ import annotations

import pytest
from django.conf import settings


@pytest.mark.django_db
def test_health_response_carries_security_headers(client):
    response = client.get("/api/v1/health")
    assert "frame-ancestors 'none'" in response["Content-Security-Policy"]
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Referrer-Policy"] == "same-origin"


def test_cache_backend_is_not_per_process_memory():
    """LocMem is allowed only in the test settings module."""
    backend = settings.CACHES["default"]["BACKEND"]
    if settings.ENVIRONMENT == "test":
        assert "LocMemCache" in backend
    else:
        assert "LocMemCache" not in backend
