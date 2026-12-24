"""Regression tests for the fourth security audit's fixes."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.hackatime import client as hackatime_client
from apps.hackatime import services as hackatime_services
from apps.hackatime.models import HackatimeAccount

# -- hackatime: identity relink after disconnect ------------------------------


@pytest.fixture
def _keys(settings):
    from cryptography.fernet import Fernet

    settings.FIELD_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]


def _connect(user, hackatime_id):
    request = RequestFactory().get("/")
    request.session = {
        hackatime_services.SESSION_STATE: "s",
        hackatime_services.SESSION_VERIFIER: "v",
    }
    with (
        patch.object(
            hackatime_client,
            "exchange_code",
            return_value=hackatime_client.HackatimeTokens(access_token="t", scope="read"),
        ),
        patch.object(hackatime_client, "fetch_profile", return_value={"id": hackatime_id}),
    ):
        return hackatime_services.complete_connection(
            user=user, code="c", state="s", request=request
        )


def test_disconnect_keeps_the_identity_claimed(make_user, _keys):
    first, second = make_user(), make_user()
    _connect(first, 9001)

    api = APIClient()
    api.force_authenticate(first)
    assert api.post("/api/v1/hackatime/disconnect").status_code == 204

    account = HackatimeAccount.objects.get(user=first)
    assert account.hackatime_user_id == "9001"
    assert not account.has_token
    with pytest.raises(hackatime_services.IdentityInUse):
        _connect(second, 9001)


def test_disconnected_owner_can_reconnect_the_same_identity(make_user, _keys):
    user = make_user()
    _connect(user, 9001)
    hackatime_services.disconnect(user=user)
    assert _connect(user, 9001).has_token


def test_account_cannot_swap_to_a_second_identity(make_user, _keys):
    first, second = make_user(), make_user()
    _connect(first, 9001)

    with pytest.raises(hackatime_services.IdentityInUse):
        _connect(first, 9002)
    assert HackatimeAccount.objects.get(user=first).hackatime_user_id == "9001"
    # 9001 is still held, so the second account cannot take it either.
    with pytest.raises(hackatime_services.IdentityInUse):
        _connect(second, 9001)


def test_database_rejects_the_same_identity_on_two_accounts(make_user, _keys):
    from django.db import IntegrityError, transaction

    first, second = make_user(), make_user()
    HackatimeAccount.objects.create(user=first, hackatime_user_id="9001")
    with pytest.raises(IntegrityError), transaction.atomic():
        HackatimeAccount.objects.create(user=second, hackatime_user_id="9001")
    # Empty ids are not identities and may repeat.
    HackatimeAccount.objects.filter(user=first).update(hackatime_user_id="")
    HackatimeAccount.objects.create(user=second, hackatime_user_id="")


def test_released_identity_can_be_linked_elsewhere(make_user, _keys):
    from apps.audit.models import AuditEvent

    admin, first, second = make_user(), make_user(), make_user()
    account = _connect(first, 9001)
    hackatime_services.release_identity(account=account, actor=admin)

    assert _connect(second, 9001).hackatime_user_id == "9001"
    assert AuditEvent.objects.filter(action="hackatime.released").exists()


def test_settings_page_shows_a_disconnected_account_as_not_connected(client, make_user, _keys):
    user = make_user()
    _connect(user, 9001)
    hackatime_services.disconnect(user=user)
    client.force_login(user)

    body = client.get("/settings/").content.decode()
    assert "Not connected yet." in body


# -- program: env_export newline injection ------------------------------------


@pytest.mark.parametrize("value", ["Bean\nSECRET_KEY=x", "Bean\rX=1", "tab\there"])
def test_setup_text_rejects_control_characters(value):
    from apps.program import conf
    from apps.program.services import clean_value

    with pytest.raises(ValueError, match="line breaks"):
        clean_value(conf.BY_KEY["name"], value)


def test_setup_list_items_reject_control_characters():
    from apps.program import conf
    from apps.program.services import clean_value

    field = next(f for f in conf.FIELDS if f.kind == "list")
    with pytest.raises(ValueError, match="line breaks"):
        clean_value(field, ["ok", "bad\nDATABASE_URL=x"])


def test_env_export_keeps_each_value_on_one_line(db):
    # Values stored before input validation existed still export safely.
    from apps.program import services

    real = services._current

    def stored(field, snap):
        if field.key in ("name", "tagline"):
            return 'Bean"\nSECRET_KEY=x\rDEBUG=1'
        return real(field, snap)

    with patch.object(services, "_current", stored):
        out = services.env_export()
    lines = out.splitlines()
    assert not any(line.startswith(("SECRET_KEY=", "DEBUG=")) for line in lines)
    assert any(line.endswith('"Bean\\"\\nSECRET_KEY=x\\rDEBUG=1"') for line in lines)


# -- reviews: Ari decisions for submissions Ari does not hold ------------------


def _ari_project(make_user, *, ari_id="ari_1", total_seconds=None):
    from apps.projects.models import Project, ProjectState
    from apps.reviews.models import Review, ReviewStatus

    project = Project.objects.create(user=make_user(), name="Engine", total_seconds=total_seconds)
    Project.objects.filter(pk=project.pk).update(state=ProjectState.IN_REVIEW)
    project.refresh_from_db()
    Review.objects.create(project=project, ari_id=ari_id, status=ReviewStatus.PENDING)
    return project


def _approve(project, *, ari_id="ari_1", minutes=60):
    payload = {"event": "review.approved", "external_id": str(project.pk)}
    if ari_id is not None:
        payload["id"] = ari_id
    payload["review"] = {"approved_minutes": minutes}
    return payload


def test_ari_cannot_decide_an_own_review_submission(make_user, settings):
    from apps.ledger.models import LedgerEntry
    from apps.reviews.services import apply_ari_event
    from config.spec import parse_spec

    settings.YSWS = parse_spec({"reviews": {"mode": "own"}})
    project = _ari_project(make_user, ari_id="")
    result = apply_ari_event(_approve(project, ari_id="anything"), delivery_id="d1")

    project.refresh_from_db()
    assert (result.handled, result.reason) == (False, "not_an_ari_review")
    assert project.state == "in_review"
    assert not LedgerEntry.objects.filter(project=project).exists()


def test_ari_cannot_decide_a_review_with_no_ari_id(make_user):
    from apps.reviews.services import apply_ari_event

    project = _ari_project(make_user, ari_id="")
    result = apply_ari_event(_approve(project, ari_id="anything"), delivery_id="d1")
    assert result.reason == "not_an_ari_review"


def test_ari_decision_without_an_id_is_stale(make_user):
    from apps.reviews.services import apply_ari_event

    project = _ari_project(make_user)
    result = apply_ari_event(_approve(project, ari_id=None), delivery_id="d1")
    project.refresh_from_db()
    assert result.reason == "stale_submission"
    assert project.state == "in_review"


def test_ari_approval_is_capped_at_logged_time(make_user):
    from apps.reviews.models import Review
    from apps.reviews.services import apply_ari_event

    project = _ari_project(make_user, total_seconds=1800)
    assert apply_ari_event(_approve(project, minutes=600), delivery_id="d1").handled
    assert Review.objects.get(project=project).approved_seconds == 1800


@pytest.mark.parametrize("minutes", [float("inf"), float("nan")])
def test_ari_approval_ignores_non_finite_minutes(make_user, minutes):
    from apps.reviews.models import Review
    from apps.reviews.services import apply_ari_event

    project = _ari_project(make_user)
    assert apply_ari_event(_approve(project, minutes=minutes), delivery_id="d1").handled
    assert Review.objects.get(project=project).approved_seconds == 0


# -- program: setup writes from an unlocked anonymous session need CSRF --------


@pytest.mark.django_db
def test_unlocked_setup_session_writes_need_a_csrf_token(settings):
    settings.SETUP_CODE = "let-me-in"
    client = APIClient(enforce_csrf_checks=True)
    assert (
        client.post("/api/v1/setup/unlock", {"code": "let-me-in"}, format="json").status_code == 200
    )
    item = {"name": "Sticker", "price": "5", "stock": "3", "is_active": "true"}

    forged = client.post("/api/v1/setup/shop-items", item)
    assert forged.status_code == 403
    forged = client.patch("/api/v1/setup", {"values": {"name": "X"}}, format="json")
    assert forged.status_code == 403

    token = client.get("/api/v1/session").json()["csrf_token"]
    response = client.patch(
        "/api/v1/setup", {"values": {"name": "First Run"}}, format="json", HTTP_X_CSRFTOKEN=token
    )
    assert response.status_code == 200
    assert client.get("/api/v1/setup").status_code == 200


# -- accounts: promote_admin on a stale identifier ------------------------------


def _user(make_user, hca_id, email):
    from apps.accounts.models import User

    user = make_user()
    User.objects.filter(pk=user.pk).update(hca_id=hca_id, email=email)
    user.refresh_from_db()
    return user


def test_promote_admin_prefers_an_exact_hca_id(make_user):
    from django.core.management import call_command

    holder = _user(make_user, "ident!b", "shared@example.test")
    owner = _user(make_user, "shared@example.test", None)
    call_command("promote_admin", "shared@example.test", "--yes")

    owner.refresh_from_db()
    holder.refresh_from_db()
    assert owner.role == "admin" and holder.role != "admin"


def test_promote_admin_by_email_asks_first(make_user):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    user = _user(make_user, "ident!a", "ada@example.test")
    with patch("builtins.input", return_value="no"), pytest.raises(CommandError):
        call_command("promote_admin", "ada@example.test")
    user.refresh_from_db()
    assert user.role != "admin"

    with patch("builtins.input", return_value="yes"):
        call_command("promote_admin", "ada@example.test")
    user.refresh_from_db()
    assert user.role == "admin"


def test_promote_admin_retires_the_setup_code(make_user):
    from django.core.management import call_command

    from apps.program import services
    from apps.program.models import ProgramConfig

    services.new_setup_code()
    call_command("promote_admin", make_user().hca_id)
    assert ProgramConfig.objects.get().setup_code_hash == ""
