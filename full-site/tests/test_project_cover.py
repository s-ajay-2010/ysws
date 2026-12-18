"""Project cover pictures: uploaded through their own multipart endpoint."""

from __future__ import annotations

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.projects.models import Project

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _api(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client


def _upload(api, project, data, name="pic.png", content_type="image/png"):
    upload = SimpleUploadedFile(name, data, content_type=content_type)
    return api.post(f"/api/v1/projects/{project.pk}/cover/", {"cover": upload}, format="multipart")


def test_owner_sets_and_replaces_a_cover(make_user, django_capture_on_commit_callbacks):
    owner = make_user()
    project = Project.objects.create(user=owner, name="Engine")
    api = _api(owner)

    response = _upload(api, project, PNG, name="evil.svg", content_type="image/svg+xml")
    assert response.status_code == 200
    project.refresh_from_db()
    first = project.cover.name
    # Stored under the extension its content proves.
    assert first.startswith("projects/covers/cover") and first.endswith(".png")
    assert response.json()["cover_url"] == project.cover.url
    assert default_storage.exists(first)

    with django_capture_on_commit_callbacks(execute=True):
        assert _upload(api, project, JPEG, name="b.jpg").status_code == 200
    project.refresh_from_db()
    assert project.cover.name.endswith(".jpg")
    assert not default_storage.exists(first), "the replaced file is cleaned up"


def test_cover_shows_on_the_project_card(client, make_user):
    owner = make_user()
    project = Project.objects.create(user=owner, name="Engine")
    _upload(_api(owner), project, PNG)
    project.refresh_from_db()
    client.force_login(owner)
    assert project.cover.url.encode() in client.get("/home").content


def test_non_images_are_refused(make_user):
    owner = make_user()
    project = Project.objects.create(user=owner, name="Engine")
    response = _upload(_api(owner), project, b"<svg onload=alert(1)>")
    assert response.status_code == 400
    assert response.json()["code"] == "cover_invalid"
    project.refresh_from_db()
    assert not project.cover


def test_only_the_owner_can_change_a_cover(make_user):
    project = Project.objects.create(user=make_user(), name="Engine")
    assert _upload(_api(make_user()), project, PNG).status_code == 403
    assert _upload(_api(make_user(is_reviewer=True)), project, PNG).status_code == 403
    project.refresh_from_db()
    assert not project.cover


def test_owner_removes_a_cover(make_user, django_capture_on_commit_callbacks):
    owner = make_user()
    project = Project.objects.create(user=owner, name="Engine")
    api = _api(owner)
    _upload(api, project, PNG)
    project.refresh_from_db()
    name = project.cover.name

    with django_capture_on_commit_callbacks(execute=True):
        response = api.delete(f"/api/v1/projects/{project.pk}/cover/")
    assert response.status_code == 200
    assert response.json()["cover_url"] is None
    assert not default_storage.exists(name)
