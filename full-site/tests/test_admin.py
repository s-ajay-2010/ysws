"""The Django admin must not be a way around Hack Club Auth."""

from __future__ import annotations

import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.management.commands import changepassword
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import NoReverseMatch, reverse

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "correct-horse-battery-staple"


def _admin(make_user) -> User:
    return make_user(role="admin", is_superuser=True)


def test_admin_opens_for_a_hca_session(make_user):
    admin = _admin(make_user)
    client = Client()
    client.force_login(admin)

    assert client.get("/django-admin/").status_code == 200
    assert client.get(f"/django-admin/accounts/user/{admin.pk}/change/").status_code == 200


def test_admin_cannot_set_another_users_password(make_user):
    admin = _admin(make_user)
    target = make_user()
    client = Client()
    client.force_login(admin)

    before = target.password
    # The auth admin's set-password route (named "auth_user_password_change") is
    # not registered here, and posting the old form does nothing.
    with pytest.raises(NoReverseMatch):
        reverse("admin:auth_user_password_change", args=[target.pk])

    client.post(
        f"/django-admin/accounts/user/{target.pk}/password/",
        {"password1": PASSWORD, "password2": PASSWORD, "usable_password": "true"},
    )
    target.refresh_from_db()
    assert target.password == before
    assert target.has_usable_password() is False


def test_admin_change_form_has_no_password(make_user):
    admin = _admin(make_user)
    target = make_user()
    client = Client()
    client.force_login(admin)

    response = client.get(f"/django-admin/accounts/user/{target.pk}/change/")
    assert response.status_code == 200
    assert "password" not in response.context["adminform"].form.fields
    body = response.content.decode()
    assert "Set password" not in body
    assert "Reset password" not in body


def test_admin_created_account_has_no_local_password(make_user):
    admin = _admin(make_user)
    client = Client()
    client.force_login(admin)

    response = client.post(
        "/django-admin/accounts/user/add/",
        {
            "hca_id": "hca-provisioned-reviewer",
            "email": "provisioned@example.com",
            "display_name": "Provisioned Reviewer",
            "role": "user",
            "is_reviewer": "on",
            "_save": "Save",
        },
    )
    assert response.status_code == 302

    created = User.objects.get(hca_id="hca-provisioned-reviewer")
    assert created.has_usable_password() is False
    assert created.is_reviewer is True


def test_no_local_password_passes_validation(make_user):
    # Settings refuse every password, so no Django path can store a usable one.
    with pytest.raises(ValidationError, match="Hack Club Auth"):
        validate_password(PASSWORD, make_user())


def test_changepassword_command_refuses(make_user, monkeypatch):
    # Django's own command is left in place; validation is what stops it, so it
    # reports the reason instead of writing a hash nobody could sign in with.
    monkeypatch.setattr(changepassword.getpass, "getpass", lambda prompt="Password: ": PASSWORD)

    user = make_user()
    before = user.password

    with pytest.raises(CommandError, match="Aborting password change"):
        call_command("changepassword", user.hca_id)

    user.refresh_from_db()
    assert user.password == before
    assert user.has_usable_password() is False


def test_password_cannot_authenticate_anyone(make_user):
    user = make_user()
    # Even a usable password written directly to the row (an old admin, a
    # management command, a hand-edited database) must not open a session.
    user.set_password(PASSWORD)
    user.save(update_fields=["password"])
    assert user.has_usable_password() is True

    assert authenticate(username=user.hca_id, password=PASSWORD) is None

    client = Client()
    response = client.post(
        "/django-admin/login/",
        {"username": user.hca_id, "password": PASSWORD, "next": "/django-admin/"},
    )
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session
    assert client.get("/django-admin/").status_code == 302
