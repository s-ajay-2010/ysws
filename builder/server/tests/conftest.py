from __future__ import annotations

import pytest
from django.test import Client

from forge.models import Account

NDA = "https://nda.example.test"


@pytest.fixture(autouse=True)
def _builder_settings(settings):
    from django.core.cache import cache

    cache.clear()  # NDA answers and discovery documents are cached
    settings.NDA_API_BASE = NDA
    settings.BUILDER_REQUIRE_NDA = False
    settings.HACKCLUB_CLIENT_ID = ""
    settings.HACKCLUB_CLIENT_SECRET = ""


def signed_in_client(account: Account) -> Client:
    client = Client(enforce_csrf_checks=True)
    session = client.session
    session["account_id"] = account.pk
    session.save()
    return client


@pytest.fixture
def account(db):
    return Account.objects.create(
        hca_sub="hca-org-1", name="Org Person", email="org@example.com", slack_id="UORG0001"
    )


@pytest.fixture
def client(account):
    return signed_in_client(account)
