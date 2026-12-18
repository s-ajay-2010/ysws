import pytest
from django.test import override_settings

pytestmark = pytest.mark.django_db


def test_site_disabled(client):
    with override_settings(SITE_DISABLED=True):
        root = client.get("/")
        assert root.status_code == 200
        assert b"disabled" in root.content
        assert client.get("/api/v1/health").status_code == 404
        assert client.get("/api/v1/me").status_code == 404


def test_site_enabled_root_renders_landing_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"YSWS" in response.content
    assert b"Sign in with Hack Club" in response.content
