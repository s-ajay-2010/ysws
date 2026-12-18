"""Regression tests for the December 2026 security audit findings.

Each section names the finding it pins down, so a later change that reopens
one fails here with an obvious name.
"""

from __future__ import annotations

import pytest
from django.contrib.admin.sites import site as admin_site
from django.db.models import RestrictedError
from django.test import RequestFactory
from rest_framework.test import APIClient
from test_panel import _user_post
from waffle.models import Flag

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import ORDER_PLACED
from apps.hackatime import client as hackatime_client
from apps.hackatime.client import HackatimeError
from apps.ledger.models import LedgerEntry
from apps.ledger.services import balance_for, credit_ship
from apps.projects.models import HackatimeLink, Project, ProjectState
from apps.projects.services import HackatimeLinkError, set_hackatime_projects
from apps.shop.models import FulfillmentMethod, Order, OrderState, ShopItem
from apps.shop.services import ShopError, cancel_order, fulfill_order, refund_order

pytestmark = pytest.mark.django_db

ORDERS_URL = "/api/v1/shop/orders/"


def _api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def _project(user, *, state=ProjectState.DRAFT, links=("engine",)):
    project = Project.objects.create(
        user=user,
        name="Analytical engine",
        repo_url="https://github.com/example/engine",
        demo_url="https://engine.example",
    )
    for name in links:
        HackatimeLink.objects.create(project=project, user=user, name=name)
    if state != ProjectState.DRAFT:
        # ``state`` is a protected FSM field; tests jump straight to a state.
        Project.objects.filter(pk=project.pk).update(state=state)
        project.refresh_from_db()
    return project


def _approved(user, links=("engine",)):
    project = _project(user, state=ProjectState.APPROVED, links=links)
    credit_ship(user=user, project=project, seconds=3 * 3600)
    return project


# -- Finding 1: deleting a shipped project freed its hours -------------------


@pytest.mark.parametrize("state", [ProjectState.IN_REVIEW, ProjectState.APPROVED])
def test_a_shipped_project_cannot_be_deleted_by_its_owner(make_user, state):
    owner = make_user()
    project = _project(owner, state=state)

    response = _api(owner).delete(f"/api/v1/projects/{project.pk}/")

    assert response.status_code == 409
    assert response.json()["code"] == "project_locked"
    assert Project.objects.filter(pk=project.pk).exists()
    assert HackatimeLink.objects.filter(project=project).count() == 1


def test_an_admin_cannot_delete_a_shipped_project_either(make_user):
    project = _approved(make_user())
    response = _api(make_user(role="admin")).delete(f"/api/v1/projects/{project.pk}/")
    assert response.status_code == 409
    assert Project.objects.filter(pk=project.pk).exists()


def test_paid_hours_cannot_be_linked_to_a_second_project(make_user):
    owner = make_user()
    _approved(owner, links=("engine",))
    _api(owner).delete(f"/api/v1/projects/{Project.objects.get().pk}/")

    second = _project(owner, links=())
    with pytest.raises(HackatimeLinkError, match="already linked"):
        set_hackatime_projects(second, ["engine"])


def test_a_paid_project_row_is_protected_in_the_database(make_user):
    project = _approved(make_user())
    with pytest.raises(RestrictedError):
        project.delete()
    assert LedgerEntry.objects.get(project=project).amount > 0


def test_a_paid_project_stays_locked_even_if_its_state_moves_back(make_user):
    owner = make_user()
    project = _approved(owner)
    Project.objects.filter(pk=project.pk).update(state=ProjectState.DRAFT)
    assert _api(owner).delete(f"/api/v1/projects/{project.pk}/").status_code == 409


@pytest.mark.parametrize(
    "state", [ProjectState.DRAFT, ProjectState.NEEDS_CHECKPOINT, ProjectState.REJECTED]
)
def test_an_unpaid_editable_project_can_still_be_deleted(make_user, state):
    owner = make_user()
    project = _project(owner, state=state)
    assert _api(owner).delete(f"/api/v1/projects/{project.pk}/").status_code == 204
    assert not Project.objects.filter(pk=project.pk).exists()


def test_deleting_a_user_still_removes_their_paid_projects(make_user):
    owner = make_user()
    project = _approved(owner)
    owner.delete()
    assert not Project.objects.filter(pk=project.pk).exists()
    assert not LedgerEntry.objects.filter(user_id=owner.pk).exists()


# -- Finding 2: impersonation had no privilege-tier checks --------------------


@pytest.mark.parametrize(
    "target_fields",
    [
        {"role": "admin"},
        {"role": "user", "is_superuser": True, "is_staff": True},
        {"role": "user", "is_staff": True},
    ],
)
def test_admins_cannot_impersonate_privileged_accounts(make_user, target_fields):
    admin = make_user(role="admin")
    target = make_user(**target_fields)
    client = _api(admin)

    response = client.post(f"/api/v1/users/{target.pk}/impersonate")

    assert response.status_code == 403
    assert response.json()["code"] == "impersonation_forbidden"
    assert client.get("/api/v1/me").json()["hca_id"] == admin.hca_id


def test_a_superuser_cannot_impersonate_another_superuser(make_user):
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    other = make_user(role="admin", is_superuser=True, is_staff=True)
    assert _api(boss).post(f"/api/v1/users/{other.pk}/impersonate").status_code == 403


def test_admin_cannot_reach_superuser_by_impersonation(make_user):
    """The original attack: impersonate a superuser, then promote yourself."""
    admin = make_user(role="admin")
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    client = _api(admin)

    client.post(f"/api/v1/users/{boss.pk}/impersonate")
    # The panel reads a form, so post one (APIClient defaults to JSON here).
    response = client.post(
        "/admin/users/", _user_post(admin, is_superuser="on", is_staff="on"), format="multipart"
    )
    assert response.status_code == 302

    admin.refresh_from_db()
    assert not admin.is_superuser


def test_actions_while_impersonating_record_the_real_admin(make_user):
    Flag.objects.create(name="shop_open", everyone=True)
    admin = make_user(role="admin")
    participant = make_user()
    LedgerEntry.objects.create(
        user=participant, kind="ship", amount=100, seconds=1, reason="t", idempotency_key="imp:1"
    )
    item = ShopItem.objects.create(name="Mug", price=30, stock=5)
    client = _api(admin)

    client.post(f"/api/v1/users/{participant.pk}/impersonate")
    assert client.post(ORDERS_URL, {"item_id": item.pk}, format="json").status_code == 201

    event = AuditEvent.objects.get(action=ORDER_PLACED)
    assert event.actor_id == participant.pk
    assert event.metadata["impersonated_by"] == admin.pk


def test_ordinary_actions_carry_no_impersonation_marker(make_user):
    Flag.objects.create(name="shop_open", everyone=True)
    buyer = make_user()
    LedgerEntry.objects.create(
        user=buyer, kind="ship", amount=100, seconds=1, reason="t", idempotency_key="imp:2"
    )
    item = ShopItem.objects.create(name="Mug", price=30, stock=5)
    _api(buyer).post(ORDERS_URL, {"item_id": item.pk}, format="json")
    assert "impersonated_by" not in AuditEvent.objects.get(action=ORDER_PLACED).metadata


# -- Finding 3: admins could pay themselves -----------------------------------


def test_an_admin_cannot_change_their_own_balance(client, make_user):
    admin = make_user(role="admin")
    client.force_login(admin)

    response = client.post(
        "/admin/users/", _user_post(admin, balance="100000", balance_reason="correction")
    )

    assert response.status_code == 302
    assert balance_for(admin) == 0
    assert not LedgerEntry.objects.filter(user=admin).exists()


def test_an_admin_can_still_change_someone_elses_balance(client, make_user):
    admin, person = make_user(role="admin"), make_user()
    client.force_login(admin)
    client.post("/admin/users/", _user_post(person, balance="40", balance_reason="prize"))
    assert balance_for(person) == 40


def test_an_admin_can_still_save_their_own_profile(client, make_user):
    admin = make_user(role="admin", display_name="Old")
    client.force_login(admin)
    client.post("/admin/users/", _user_post(admin, display_name="New"))
    admin.refresh_from_db()
    assert admin.display_name == "New"


def _admin_order(admin, state=OrderState.PENDING):
    item = ShopItem.objects.create(name="Smolhaj", price=40, stock=3)
    LedgerEntry.objects.create(
        user=admin,
        kind="purchase",
        amount=-40,
        seconds=0,
        reason="t",
        idempotency_key=f"o:{item.pk}",
    )
    order = Order.objects.create(user=admin, item=item, quantity=1, unit_price=40, total_amount=40)
    if state != OrderState.PENDING:
        Order.objects.filter(pk=order.pk).update(state=state)
        order.refresh_from_db()
    return order


@pytest.mark.parametrize("state", [OrderState.PENDING, OrderState.FULFILLED])
def test_an_admin_cannot_refund_their_own_order(make_user, state):
    admin = make_user(role="admin")
    order = _admin_order(admin, state)

    response = _api(admin).post(f"{ORDERS_URL}{order.pk}/refund/")

    assert response.status_code == 403
    assert response.json()["code"] == "own_order"
    order.refresh_from_db()
    assert order.state == state and order.refunded_amount == 0
    assert balance_for(admin) == -40


def test_an_admin_cannot_cancel_their_own_order(make_user):
    admin = make_user(role="admin")
    order = _admin_order(admin)
    assert _api(admin).post(f"{ORDERS_URL}{order.pk}/cancel/").status_code == 403
    with pytest.raises(ShopError):
        cancel_order(order, actor=admin)
    order.refresh_from_db()
    assert order.state == OrderState.PENDING


def test_another_admin_can_refund_it(make_user):
    admin, colleague = make_user(role="admin"), make_user(role="admin")
    order = _admin_order(admin)
    fulfill_order(order, actor=colleague, method=FulfillmentMethod.HCB)
    refunded = refund_order(order, actor=colleague)
    assert refunded.state == OrderState.REFUNDED
    assert balance_for(admin) == 0


def test_own_orders_show_no_usable_cancel_or_refund_button(client, make_user):
    admin = make_user(role="admin")
    pending = _admin_order(admin)
    client.force_login(admin)
    page = client.get("/admin/orders/").content.decode()
    assert f"/api/v1/shop/orders/{pending.pk}/cancel/" not in page
    assert f"/api/v1/shop/orders/{pending.pk}/refund/" not in page
    assert "refund your own order" in page


# -- Finding 4: the project API ignored the review lock -----------------------


@pytest.mark.parametrize("state", [ProjectState.IN_REVIEW, ProjectState.APPROVED])
def test_a_shipped_project_cannot_be_edited_through_the_api(make_user, state):
    owner = make_user()
    project = _project(owner, state=state)
    api = _api(owner)
    url = f"/api/v1/projects/{project.pk}/"

    patch = api.patch(url, {"repo_url": "https://github.com/other/repo"}, format="json")
    put = api.put(url, {"name": "x", "repo_url": "https://github.com/other/repo"}, format="json")

    assert patch.status_code == 409 and put.status_code == 409
    project.refresh_from_db()
    assert project.repo_url == "https://github.com/example/engine"


def test_a_shipped_projects_cover_is_locked(make_user):
    from django.core.files.uploadedfile import SimpleUploadedFile

    owner = make_user()
    project = _project(owner, state=ProjectState.IN_REVIEW)
    png = SimpleUploadedFile("p.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 32, content_type="image/png")
    url = f"/api/v1/projects/{project.pk}/cover/"
    assert _api(owner).post(url, {"cover": png}, format="multipart").status_code == 409
    assert _api(owner).delete(url).status_code == 409


def test_a_draft_project_can_still_be_edited(make_user):
    owner = make_user()
    project = _project(owner)
    response = _api(owner).patch(
        f"/api/v1/projects/{project.pk}/", {"name": "Renamed"}, format="json"
    )
    assert response.status_code == 200
    project.refresh_from_db()
    assert project.name == "Renamed"


def test_other_people_still_get_403_not_409(make_user):
    project = _project(make_user(), state=ProjectState.APPROVED)
    stranger = _api(make_user())
    assert stranger.delete(f"/api/v1/projects/{project.pk}/").status_code == 403


# -- Needs-validation item: commas in Hackatime project names -----------------


def test_hackatime_names_with_commas_cannot_be_linked(make_user):
    project = _project(make_user(), links=())
    with pytest.raises(HackatimeLinkError, match="comma"):
        set_hackatime_projects(project, ["game,engine"])
    assert not project.hackatime_links.exists()


def test_the_stats_client_refuses_a_comma_in_the_project_filter(settings, respx_mock):
    settings.HACKATIME_API_BASE = "https://hackatime.test"
    route = respx_mock.get(url__startswith="https://hackatime.test")
    with pytest.raises(HackatimeError):
        hackatime_client.fetch_stats("t", "1", projects=["game,engine"])
    assert not route.called


# -- Hygiene: Django admin access fields --------------------------------------


def test_django_admin_access_fields_are_superuser_only(make_user):
    model_admin = admin_site._registry[User]
    staff = make_user(role="admin")
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    person = make_user()
    request = RequestFactory().get("/")

    request.user = staff
    assert "is_superuser" in model_admin.get_readonly_fields(request, person)
    request.user = boss
    assert "is_superuser" not in model_admin.get_readonly_fields(request, person)
    # Not even a superuser edits their own access.
    assert "is_superuser" in model_admin.get_readonly_fields(request, boss)


def test_django_admin_user_page_renders_and_ignores_posted_access(client, make_user):
    from django.contrib.auth.models import Permission

    staff = make_user(role="admin")
    staff.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_user", "change_user"])
    )
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    person = make_user()
    url = f"/django-admin/accounts/user/{person.pk}/change/"

    client.force_login(boss)
    assert client.get(url).status_code == 200

    client.force_login(staff)
    assert client.get(url).status_code == 200
    # A staff account editing itself can't tick its way to superuser.
    own = f"/django-admin/accounts/user/{staff.pk}/change/"
    assert client.get(own).status_code == 200
    client.post(
        own,
        {
            "email": staff.email,
            "display_name": staff.display_name,
            "slack_id": "",
            "role": "admin",
            "verification_status": "",
            "is_active": "on",
            "banned_reason": "",
            "is_staff": "on",
            "is_superuser": "on",
        },
    )
    staff.refresh_from_db()
    assert not staff.is_superuser


def test_impersonation_start_and_stop_are_both_audited(make_user):
    admin, participant = make_user(role="admin"), make_user()
    client = _api(admin)
    client.post(f"/api/v1/users/{participant.pk}/impersonate")
    client.post("/api/v1/impersonate/stop")
    actions = list(
        AuditEvent.objects.filter(target_id=str(participant.pk))
        .order_by("id")
        .values_list("actor_id", "metadata__action")
    )
    assert (admin.pk, "impersonate_start") in actions
    assert (admin.pk, "impersonate_stop") in actions
