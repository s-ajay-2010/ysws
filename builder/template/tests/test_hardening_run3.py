"""Regression tests for the hardening notes from the second December 2026 audit.

None of these were exploitable on their own; each pins a defence so it can't
quietly disappear.
"""

from __future__ import annotations

import hashlib
import hmac
import time

import pytest
from django.conf import settings as django_settings
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.accounts.services import sync_user_from_claims
from apps.common.ratelimit import identity_for
from apps.integrations.slack import verify_signature
from apps.projects.models import Project, ProjectState
from apps.reviews import ari
from apps.reviews.models import Review, ReviewStatus
from apps.reviews.services import apply_ari_event
from apps.shop.models import ShopItem
from apps.shop.services import ShopError, create_order
from apps.web.forms import ProjectShipForm
from config.settings.validation import production_config_errors

pytestmark = pytest.mark.django_db


# -- webhook signatures --------------------------------------------------------


def _slack_sig(secret: str, ts: str, body: bytes) -> str:
    base = f"v0:{ts}:".encode() + body
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def test_slack_signs_the_raw_body():
    ts = str(int(time.time()))
    body = b'{"text": "caf\xe9"}'  # not valid UTF-8
    assert verify_signature("s3cret", ts, body, _slack_sig("s3cret", ts, body))
    # A different invalid body no longer shares the signature.
    assert not verify_signature(
        "s3cret", ts, b'{"text": "caf\xe8"}', _slack_sig("s3cret", ts, body)
    )


def test_non_ascii_signature_headers_are_refused_not_crashed(settings):
    ts = str(int(time.time()))
    assert verify_signature("s3cret", ts, b"{}", "v0=caf\xe9") is False

    settings.ARI_WEBHOOK_SECRET = "s3cret"
    assert (
        ari.verify_delivery(raw_body=b"{}", timestamp=ts, delivery_id="d", signature="\xe9")
        is False
    )


# -- Ari decisions -------------------------------------------------------------


def test_a_late_decision_does_not_rewrite_a_decided_review(make_user):
    user = make_user()
    project = Project.objects.create(user=user, name="Engine")
    Project.objects.filter(pk=project.pk).update(state=ProjectState.IN_REVIEW)
    project.refresh_from_db()
    Review.objects.create(project=project, ari_id="a1", status=ReviewStatus.PENDING)

    approve = {"event": "review.approved", "external_id": str(project.pk), "id": "a1"}
    approve["review"] = {"approved_minutes": 60}
    apply_ari_event(approve, delivery_id="d1")
    late = {"event": "review.rejected", "external_id": str(project.pk), "id": "a1"}
    result = apply_ari_event(late, delivery_id="d2")

    project.refresh_from_db()
    assert not result.handled
    assert project.state == ProjectState.APPROVED
    assert Review.objects.get(project=project).status == ReviewStatus.APPROVED


# -- shop ----------------------------------------------------------------------


def test_a_free_item_is_not_for_sale(make_user):
    from waffle.models import Flag

    Flag.objects.create(name="shop_open", everyone=True)
    item = ShopItem.objects.create(name="Freebie", price=0, stock=5)
    with pytest.raises(ShopError) as exc:
        create_order(user=make_user(), item_id=item.pk, quantity=1)
    assert exc.value.code == "item_unavailable"


def test_prices_must_be_at_least_one_unit():
    with pytest.raises(ValidationError):
        ShopItem(name="Freebie", price=0, stock=1).full_clean()


def test_django_admin_derives_hours_from_the_price(client, make_user, settings):
    settings.CURRENCY_PER_HOUR = 5
    client.force_login(make_user(role="admin", is_superuser=True, is_staff=True))
    client.post(
        "/django-admin/shop/shopitem/add/",
        {
            "name": "Mug",
            "description": "",
            "price": "25",
            "hours_equivalent": "99",
            "stock": "3",
            "is_active": "on",
            "created_at_0": "2026-12-01",
            "created_at_1": "12:00:00",
        },
    )
    assert str(ShopItem.objects.get().hours_equivalent) == "5.00"


def test_a_stale_stock_edit_is_refused(client, make_user):
    client.force_login(make_user(role="admin"))
    item = ShopItem.objects.create(name="Mug", price=50, stock=5)
    # An order took one while the admin had the form open at 5.
    ShopItem.objects.filter(pk=item.pk).update(stock=4)

    client.post(
        "/admin/shop/",
        {
            "item_id": str(item.pk),
            "name": "Mug",
            "description": "",
            "price": "50",
            "stock": "10",
            "stock_was": "5",
            "is_active": "on",
        },
    )

    item.refresh_from_db()
    assert item.stock == 4


def test_editing_other_fields_keeps_the_current_stock(client, make_user):
    client.force_login(make_user(role="admin"))
    item = ShopItem.objects.create(name="Mug", price=50, stock=5)
    ShopItem.objects.filter(pk=item.pk).update(stock=4)

    client.post(
        "/admin/shop/",
        {
            "item_id": str(item.pk),
            "name": "Big mug",
            "description": "",
            "price": "50",
            "stock": "4",
            "stock_was": "4",
            "is_active": "on",
        },
    )

    item.refresh_from_db()
    assert (item.name, item.stock) == ("Big mug", 4)


# -- accounts ------------------------------------------------------------------


def test_disabling_an_account_in_the_panel_ends_its_sessions(
    client, make_user, django_capture_on_commit_callbacks
):
    from test_panel import _user_post

    person = make_user()
    APIClient().force_login(person)
    assert any(
        str(s.get_decoded().get("_auth_user_id")) == str(person.pk) for s in Session.objects.all()
    )

    client.force_login(make_user(role="admin"))
    data = {k: v for k, v in _user_post(person).items() if v is not None}
    data["is_active"] = ""
    with django_capture_on_commit_callbacks(execute=True):
        client.post("/admin/users/", data)

    person.refresh_from_db()
    assert not person.is_active
    assert not any(
        str(s.get_decoded().get("_auth_user_id")) == str(person.pk) for s in Session.objects.all()
    )


def test_sign_in_survives_a_slack_id_held_by_another_account(make_user):
    make_user(slack_id="U1")
    user, created = sync_user_from_claims({"sub": "hca-new", "slack_id": "U1", "name": "New"})
    assert created and user.slack_id in (None, "")

    existing = make_user(slack_id="U2")
    user, created = sync_user_from_claims({"sub": existing.hca_id, "slack_id": "U1"})
    assert not created and user.slack_id == "U2"


# -- settings ------------------------------------------------------------------


def test_production_refuses_the_example_secret_key_and_http_cors():
    from test_prod_validation import GOOD_CONFIG, GOOD_ENV

    placeholder = "replace-me-with-a-long-random-string-at-least-50-chars"
    errors = production_config_errors({**GOOD_CONFIG, "SECRET_KEY": placeholder}, GOOD_ENV)
    assert any("SECRET_KEY" in e for e in errors)

    cors = {**GOOD_CONFIG, "CORS_ALLOWED_ORIGINS": ["http://evil.example"]}
    assert any("CORS_ALLOWED_ORIGINS" in e for e in production_config_errors(cors, GOOD_ENV))


def test_csrf_cookie_is_http_only():
    assert django_settings.CSRF_COOKIE_HTTPONLY is True


def test_ipv6_callers_share_a_bucket_per_64():
    factory = RequestFactory()
    one = factory.get("/", REMOTE_ADDR="2001:db8:1:2::1")
    two = factory.get("/", REMOTE_ADDR="2001:db8:1:2:ffff::9")
    other = factory.get("/", REMOTE_ADDR="2001:db8:1:3::1")
    for request in (one, two, other):
        request.user = None
    assert identity_for(one) == identity_for(two) != identity_for(other)


def test_every_api_view_has_a_baseline_rate_limit(make_user, settings):
    settings.RATE_LIMITS = {**settings.RATE_LIMITS, "api_default": (2, 3600)}
    client = APIClient()
    client.force_login(make_user())
    codes = [client.get("/api/v1/projects/").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# -- ship form -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("repo", "demo", "bad"),
    [
        ("https://gitlab.com/you/project", "https://demo.example", "repo_url"),
        ("https://github.com/you/project", "ftp://demo.example/file", "demo_url"),
    ],
)
def test_the_ship_form_checks_urls_like_the_api(make_user, repo, demo, bad):
    project = Project.objects.create(user=make_user(), name="Engine")
    form = ProjectShipForm(
        {"repo_url": repo, "demo_url": demo, "hackatime_projects": ["engine"]},
        instance=project,
        hackatime_choices=["engine"],
        taken=set(),
    )
    assert not form.is_valid()
    assert bad in form.errors


def test_the_ship_form_stores_the_canonical_repo_url(make_user):
    project = Project.objects.create(user=make_user(), name="Engine")
    form = ProjectShipForm(
        {
            "repo_url": "https://github.com/You/Project.git",
            "demo_url": "https://demo.example",
            "hackatime_projects": ["engine"],
        },
        instance=project,
        hackatime_choices=["engine"],
        taken=set(),
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["repo_url"].startswith("https://github.com/")
