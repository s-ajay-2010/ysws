"""The YSWS Builder marker: X-Built-With header and /.well-known/ysws-builder.json."""

from __future__ import annotations

import pytest
from django.test import Client, override_settings

MARKER = {
    "built_with": "YSWS Builder",
    "builder": "https://builder.example",
    "build": "3f9c2a7b1d4e8f60",
}


@pytest.mark.django_db
def test_marker_header_and_well_known_file():
    with override_settings(BUILT_WITH=MARKER):
        client = Client()
        response = client.get("/healthz")
        assert response["X-Built-With"] == "YSWS Builder; build=3f9c2a7b1d4e8f60"
        assert client.get("/.well-known/ysws-builder.json").json() == MARKER


@pytest.mark.django_db
def test_no_marker_without_the_file():
    with override_settings(BUILT_WITH=None):
        client = Client()
        assert "X-Built-With" not in client.get("/healthz")
        assert client.get("/.well-known/ysws-builder.json").status_code == 404


def test_marker_file_is_validated(tmp_path, monkeypatch):
    import json

    from config.settings import base

    monkeypatch.setattr(base, "BASE_DIR", tmp_path)
    (tmp_path / "ysws-builder.json").write_text(json.dumps({"build": "not hex!"}))
    assert base._builder_marker() is None
    (tmp_path / "ysws-builder.json").write_text(json.dumps({"build": "abc123"}))
    assert base._builder_marker()["build"] == "abc123"
