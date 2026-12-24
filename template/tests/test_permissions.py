"""Role and object permissions: the 403/404 matrix, roles and bans."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import (
    ACCOUNT_BANNED,
    ACCOUNT_ROLE_CHANGED,
    ACCOUNT_UNBANNED,
    ACCOUNT_UPDATED,
)

pytestmark = pytest.mark.django_db


def _api(user=None):
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def test_anonymous_requests_are_forbidden(make_user):
    alice = make_user()
    anonymous = APIClient()

    assert anonymous.get("/api/v1/me").status_code == 403
    assert anonymous.get(f"/api/v1/users/{alice.pk}").status_code == 403
    assert anonymous.get("/api/v1/users").status_code == 403


def test_own_account_read_and_edit(make_user):
    alice = make_user()
    api = _api(alice)

    me = api.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["hca_id"] == alice.hca_id
    assert "password" not in me.json()

    updated = api.patch("/api/v1/me", {"display_name": "Alice A."}, format="json")
    assert updated.status_code == 200
    assert updated.json()["display_name"] == "Alice A."
    assert AuditEvent.objects.filter(action=ACCOUNT_UPDATED).exists()

    assert api.get(f"/api/v1/users/{alice.pk}").status_code == 200
    assert (
        api.patch(f"/api/v1/users/{alice.pk}", {"display_name": "A."}, format="json").status_code
        == 200
    )


def test_privileged_fields_cannot_be_written(make_user):
    alice = make_user()
    api = _api(alice)

    for payload in (
        {"role": "admin"},
        {"is_banned": True},
        {"email": "new@example.com"},
        {"is_eligible": True},
        {"display_name": "ok", "role": "admin"},
    ):
        response = api.patch("/api/v1/me", payload, format="json")
        assert response.status_code == 400, payload
        assert set(response.json()) <= set(payload)

    alice.refresh_from_db()
    assert alice.role == "user"
    assert not alice.is_banned


def test_other_accounts_are_hidden_on_read_and_denied_on_write(make_user):
    alice = make_user()
    bob = make_user()
    api = _api(alice)

    assert api.get(f"/api/v1/users/{bob.pk}").status_code == 404, "reads hide other accounts"
    assert (
        api.patch(f"/api/v1/users/{bob.pk}", {"display_name": "x"}, format="json").status_code
        == 403
    )


def test_reviewers_cannot_read_or_write_other_accounts(make_user):
    # Emails and Slack IDs of other accounts are for admins; reviewers see
    # makers only through the NDA-gated review API.
    reviewer = make_user(is_reviewer=True)
    bob = make_user()
    api = _api(reviewer)

    assert api.get(f"/api/v1/users/{bob.pk}").status_code == 404
    assert api.get("/api/v1/users").status_code == 403
    assert (
        api.patch(f"/api/v1/users/{bob.pk}", {"display_name": "x"}, format="json").status_code
        == 403
    )


def test_admins_can_read_and_edit_other_accounts(make_user):
    admin = make_user(role="admin")
    bob = make_user()
    api = _api(admin)

    assert api.get(f"/api/v1/users/{bob.pk}").status_code == 200
    response = api.patch(f"/api/v1/users/{bob.pk}", {"display_name": "Bobby"}, format="json")
    assert response.status_code == 200
    bob.refresh_from_db()
    assert bob.display_name == "Bobby"


def test_user_list_is_admin_only(make_user):
    alice = make_user()
    reviewer = make_user(is_reviewer=True)
    admin = make_user(role="admin")

    assert _api(alice).get("/api/v1/users").status_code == 403
    assert _api(reviewer).get("/api/v1/users").status_code == 403

    response = _api(admin).get("/api/v1/users")
    assert response.status_code == 200
    assert "results" in response.json()


def test_role_changes_are_admin_only_and_audited(make_user):
    admin = make_user(role="admin")
    bob = make_user()
    reviewer = make_user(is_reviewer=True)
    plain = make_user()

    url = f"/api/v1/users/{bob.pk}/role"
    assert _api(plain).post(url, {"role": "admin"}, format="json").status_code == 403
    assert _api(reviewer).post(url, {"role": "admin"}, format="json").status_code == 403
    # Reviewer is a flag now, not a role.
    assert _api(admin).post(url, {"role": "reviewer"}, format="json").status_code == 400

    to_admin = _api(admin).post(url, {"role": "admin", "reason": "trusted"}, format="json")
    assert to_admin.status_code == 200
    assert to_admin.json()["role"] == "admin"
    bob.refresh_from_db()
    assert bob.is_staff is True

    audit = AuditEvent.objects.get(action=ACCOUNT_ROLE_CHANGED)
    assert audit.actor == admin
    assert audit.metadata == {"from": "user", "to": "admin", "reason": "trusted"}


def test_admin_cannot_change_their_own_role(make_user):
    admin = make_user(role="admin")
    response = _api(admin).post(f"/api/v1/users/{admin.pk}/role", {"role": "user"}, format="json")

    assert response.status_code == 409
    assert response.json()["code"] == "cannot_change_own_role"
    admin.refresh_from_db()
    assert admin.role == "admin"


def test_role_change_requires_a_valid_role(make_user):
    admin = make_user(role="admin")
    bob = make_user()
    response = _api(admin).post(
        f"/api/v1/users/{bob.pk}/role", {"role": "superuser"}, format="json"
    )
    assert response.status_code == 400


def test_ban_and_unban_end_sessions_and_are_audited(make_user):
    admin = make_user(role="admin")
    bob = make_user()
    bob_client = _api(bob)
    assert bob_client.get("/api/v1/me").status_code == 200

    banned = _api(admin).post(f"/api/v1/users/{bob.pk}/ban", {"reason": "abuse"}, format="json")
    assert banned.status_code == 200
    bob.refresh_from_db()
    assert bob.is_banned is True
    assert bob.banned_reason == "abuse"
    assert AuditEvent.objects.get(action=ACCOUNT_BANNED).actor == admin

    # The stored session for Bob is gone.
    assert "_auth_user_id" not in bob_client.session
    assert bob_client.get("/api/v1/me").status_code == 403

    unbanned = _api(admin).post(f"/api/v1/users/{bob.pk}/unban")
    assert unbanned.status_code == 200
    bob.refresh_from_db()
    assert bob.is_banned is False
    assert AuditEvent.objects.filter(action=ACCOUNT_UNBANNED).exists()


def test_banned_user_with_a_live_session_is_logged_out(make_user):
    alice = make_user()
    alice_client = _api(alice)
    assert alice_client.get("/api/v1/me").status_code == 200

    # A ban that lands while a session is still usable (e.g. another worker).
    User.objects.filter(pk=alice.pk).update(is_banned=True)

    response = alice_client.get("/api/v1/me")
    assert response.status_code == 403
    assert response.json()["code"] == "account_disabled"
    assert "_auth_user_id" not in alice_client.session


def test_disabled_user_cannot_use_the_api(make_user):
    alice = make_user(is_active=False)
    assert _api(alice).get("/api/v1/me").status_code == 403


def test_ban_requires_a_reason(make_user):
    admin = make_user(role="admin")
    bob = make_user()
    response = _api(admin).post(f"/api/v1/users/{bob.pk}/ban", {}, format="json")
    assert response.status_code == 400


def test_unknown_accounts_are_404(make_user):
    admin = make_user(role="admin")
    api = _api(admin)

    assert api.get("/api/v1/users/999999").status_code == 404
    assert api.post("/api/v1/users/999999/role", {"role": "user"}, format="json").status_code == 404
