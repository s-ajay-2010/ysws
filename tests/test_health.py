"""Health and request-id behaviour."""

from __future__ import annotations

import pytest

from apps.common import views


@pytest.mark.django_db
def test_health_ok(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok", "cache": "ok"}


@pytest.mark.django_db
def test_health_reports_database_failure_as_503(client):
    class BrokenConnections:
        def __getitem__(self, alias):
            raise RuntimeError("database is down")

    original = views.connections
    views.connections = BrokenConnections()
    try:
        response = client.get("/api/v1/health")
    finally:
        views.connections = original

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == "error"


def test_request_id_is_echoed_when_valid(client):
    response = client.get("/healthz", headers={"X-Request-ID": "abc12345-request"})
    assert response["X-Request-ID"] == "abc12345-request"


def test_request_id_is_replaced_when_invalid(client):
    response = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})
    generated = response["X-Request-ID"]
    assert generated != "bad id with spaces"
    assert len(generated) == 32
