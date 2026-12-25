"""Regression tests for the builder fixes from the fifth security audit."""

from __future__ import annotations

import json

import pytest
from django.test import Client

from forge.models import Account
from tests.conftest import signed_in_client
from tests.test_accounts import hca  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


# -- sign-in: only proven, unclaimed identifiers reach the NDA lookup ------------------


def test_unverified_email_is_not_stored(hca):  # noqa: F811
    hca(Client(), email="Victim@Example.com", email_verified=False, slack_id="")
    assert Account.objects.get().email == ""


def test_an_identifier_held_by_another_account_is_not_copied(hca):  # noqa: F811
    Account.objects.create(hca_sub="hca-victim", email="victim@example.com", slack_id="UVICTIM01")
    hca(Client(), sub="hca-attacker", email="victim@example.com", slack_id="UVICTIM01")
    attacker = Account.objects.get(hca_sub="hca-attacker")
    assert (attacker.email, attacker.slack_id) == ("", "")


def test_tokens_issued_to_another_client_are_refused(hca):  # noqa: F811
    response = hca(Client(), aud=["other-client", "builder-client"], azp="other-client")
    assert response["Location"] == "/?signin=failed"
    assert not Account.objects.exists()


# -- drafts: a tab can't save into an account it wasn't editing ------------------------


def _put(client, url, body):
    token = client.get("/api/config").json()["csrf_token"]
    return client.put(
        url, data=json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=token
    )


def test_draft_saves_name_their_account(account):
    other = Account.objects.create(hca_sub="hca-other", email="other@example.com")
    browser = signed_in_client(other)  # the browser is now signed in as someone else
    stale = _put(browser, f"/api/draft?account={account.pk}", {"blueprint": {"a": 1}, "base": None})
    assert stale.status_code == 401 and stale.json()["code"] == "account_changed"
    assert browser.get(f"/api/draft?account={account.pk}").status_code == 401
    fresh = _put(browser, f"/api/draft?account={other.pk}", {"blueprint": {"a": 1}, "base": None})
    assert fresh.status_code == 200
    assert browser.get("/api/config").json()["account"]["id"] == other.pk


# -- render: local files in the template folder never ship ----------------------------


def test_template_files_skip_local_secrets(tmp_path, settings):
    from forge.render import template_files

    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "x.py").write_text("x = 1\n")
    for name in (".env", ".env.local", ".env.production", "key.pem", "dev.sqlite3", "db.sqlite3"):
        (tmp_path / name).write_text("secret")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.local.json").write_text("{}")
    (tmp_path / ".env.example").write_text("SECRET_KEY=\n")
    settings.TEMPLATE_DIR = str(tmp_path)
    assert sorted(template_files()) == [".env.example", "apps/x.py"]
