"""Builder admins: listing accounts and what they built, banning, build ids."""

from __future__ import annotations

import json

import pytest
from django.test import Client

from forge.models import Account, AdminEvent, Generation
from tests.conftest import signed_in_client
from tests.test_accounts import hca  # noqa: F401  (fixture)
from tests.test_builder import _bp, _post

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin(settings):
    settings.BUILDER_ADMINS = frozenset({"hca-admin"})
    return Account.objects.create(hca_sub="hca-admin", name="Builder Admin", email="a@example.com")


def _ban(client, pk, banned=True, reason=""):
    token = client.get("/api/config").json()["csrf_token"]
    return client.post(
        f"/api/admin/accounts/{pk}/ban",
        data=json.dumps({"banned": banned, "reason": reason}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )


def test_only_admins_reach_the_admin_api(account, admin):
    organizer = signed_in_client(account)
    for url in ("/api/admin/accounts", f"/api/admin/accounts/{account.pk}", "/api/admin/builds/x"):
        assert organizer.get(url).status_code == 403
    assert _ban(organizer, admin.pk).status_code == 403
    assert Client().get("/api/admin/accounts").status_code == 401
    assert signed_in_client(admin).get("/api/config").json()["account"]["is_admin"] is True
    assert organizer.get("/api/config").json()["account"]["is_admin"] is False


def test_admins_see_every_account_and_what_it_built(account, admin):
    organizer = signed_in_client(account)
    assert _post(organizer, "/api/download", {"blueprint": _bp()}).status_code == 200
    generation = Generation.objects.get(account=account)
    assert len(generation.build_id) == 16

    boss = signed_in_client(admin)
    listed = boss.get("/api/admin/accounts").json()["accounts"]
    row = next(a for a in listed if a["id"] == account.pk)
    assert row["generations"] == 1 and row["hca_sub"] == account.hca_sub
    detail = boss.get(f"/api/admin/accounts/{account.pk}").json()
    assert [g["id"] for g in detail["generations"]] == [generation.pk]
    full = boss.get(f"/api/admin/generations/{generation.pk}").json()
    assert full["blueprint"] and full["ysws"] and full["account"]["id"] == account.pk
    found = boss.get(f"/api/admin/builds/{generation.build_id}").json()
    assert found["id"] == generation.pk and found["account"]["id"] == account.pk
    assert boss.get("/api/admin/accounts?q=org@example").json()["accounts"][0]["id"] == account.pk


def test_a_ban_signs_the_account_out_and_keeps_it_out(account, admin, hca):  # noqa: F811
    organizer = signed_in_client(account)
    boss = signed_in_client(admin)
    response = _ban(boss, account.pk, reason="spam")
    assert response.status_code == 200 and response.json()["account"]["is_banned"]
    assert organizer.get("/api/generations").status_code == 401
    assert organizer.get("/api/config").json()["account"] is None
    event = AdminEvent.objects.get()
    assert (event.actor, event.target, event.action, event.detail) == (
        admin,
        account,
        "ban",
        {"reason": "spam"},
    )

    # Signing in again doesn't help.
    assert hca(Client(), sub=account.hca_sub)["Location"] == "/?signin=banned"

    assert _ban(boss, account.pk, banned=False).json()["account"]["is_banned"] is False
    assert signed_in_client(account).get("/api/generations").status_code == 200


def test_admins_cannot_ban_themselves_or_other_admins(admin, settings):
    other = Account.objects.create(hca_sub="hca-admin-2")
    settings.BUILDER_ADMINS = frozenset({"hca-admin", "hca-admin-2"})
    boss = signed_in_client(admin)
    assert _ban(boss, admin.pk).json()["code"] == "self"
    assert _ban(boss, other.pk).json()["code"] == "admin"
    assert not Account.objects.filter(is_banned=True).exists()


def test_generated_backends_carry_the_builder_marker(account):
    import io
    import zipfile

    response = _post(signed_in_client(account), "/api/download", {"blueprint": _bp()})
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = archive.namelist()
    marker_name = next(n for n in names if n.endswith("/ysws-builder.json"))
    marker = json.loads(archive.read(marker_name))
    assert marker["built_with"] == "YSWS Builder"
    assert marker["build"] == Generation.objects.get().build_id
    readme = archive.read(next(n for n in names if n.endswith("/README.md") and n.count("/") == 1))
    assert b"ysws-builder.json" in readme
