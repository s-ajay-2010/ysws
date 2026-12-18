"""Maintenance mode middleware: state-changing requests pause, reads do not."""

from __future__ import annotations

from dataclasses import replace

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings


def _maintenance_on():
    return override_settings(ENV_FLAGS=replace(settings.ENV_FLAGS, maintenance_mode=True))


@pytest.mark.django_db
def test_reads_still_work(client):
    with _maintenance_on():
        assert client.get("/api/v1/health").status_code == 200


@pytest.mark.django_db
def test_state_changing_request_is_blocked(client):
    with _maintenance_on():
        response = client.post("/api/v1/shop/orders")
    assert response.status_code == 503
    assert response.json()["code"] == "maintenance_mode"
    assert response["Retry-After"] == "300"


@pytest.mark.django_db
def test_unknown_webhook_path_is_exempt(client):
    """Exempt paths must reach the router (404), not the maintenance wall (503)."""
    with _maintenance_on():
        response = client.post("/api/v1/webhooks/review/")
    assert response.status_code == 404


@pytest.mark.django_db
def test_staff_can_still_write(client):
    user = get_user_model().objects.create_user("hca-admin-user", is_staff=True)
    client.force_login(user)
    with _maintenance_on():
        response = client.post("/api/v1/shop/orders")
    assert response.status_code != 503
