"""Regression tests for the second December 2026 security audit.

Each section names the finding it pins down, so a change that reopens one
fails here with an obvious name.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.accounts.roles import ban_user, set_reviewer, set_role, unban_user
from apps.hackatime import client as hackatime_client
from apps.hackatime import services as hackatime_services
from apps.hackatime.models import HackatimeAccount
from apps.ledger.models import LedgerEntry
from apps.ledger.services import credit_ship
from apps.projects.models import HackatimeLink, Project, ProjectState
from apps.projects.services import HackatimeLinkError, set_hackatime_projects
from apps.reviews.models import Review, ReviewStatus
from apps.reviews.services import ReviewError, apply_ari_event, submit_project
from apps.shop.models import ShopItem

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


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


# -- accounts/api-admin-can-ban-superuser -------------------------------------


def test_an_admin_cannot_ban_a_superuser_through_the_api(make_user):
    admin = make_user(role="admin")
    boss = make_user(role="admin", is_superuser=True, is_staff=True)

    response = _api(admin).post(f"/api/v1/users/{boss.pk}/ban", {"reason": "lockout"})

    assert response.status_code == 403
    boss.refresh_from_db()
    assert not boss.is_banned


@pytest.mark.parametrize(
    "change",
    [
        lambda actor, target: ban_user(actor=actor, target=target, reason="x"),
        lambda actor, target: unban_user(actor=actor, target=target),
        lambda actor, target: set_role(actor=actor, target=target, role="user"),
        lambda actor, target: set_reviewer(actor=actor, target=target, is_reviewer=True),
    ],
)
def test_only_a_superuser_changes_a_superusers_account(make_user, change):
    admin = make_user(role="admin")
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    with pytest.raises(PermissionDenied):
        change(admin, boss)


def test_a_superuser_can_still_ban_another_superuser(make_user):
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    other = make_user(role="admin", is_superuser=True, is_staff=True)
    assert _api(boss).post(f"/api/v1/users/{other.pk}/ban", {"reason": "x"}).status_code == 200


def test_an_admin_can_still_ban_a_participant(make_user):
    admin = make_user(role="admin")
    person = make_user()
    assert _api(admin).post(f"/api/v1/users/{person.pk}/ban", {"reason": "x"}).status_code == 200


# -- accounts/django-admin-staff-can-edit-superuser-state ---------------------


def test_django_admin_staff_cannot_ban_a_superuser(client, make_user):
    staff = make_user(role="admin")
    staff.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_user", "change_user"])
    )
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    url = f"/django-admin/accounts/user/{boss.pk}/change/"

    client.force_login(staff)
    response = client.post(
        url,
        {
            "email": boss.email,
            "display_name": boss.display_name,
            "slack_id": "",
            "role": "admin",
            "verification_status": "",
            "is_active": "on",
            "is_banned": "on",
            "banned_reason": "lockout",
        },
    )

    assert response.status_code == 403
    boss.refresh_from_db()
    assert not boss.is_banned and boss.is_active


def test_django_admin_superuser_rows_are_read_only_for_staff(make_user):
    from django.contrib.admin.sites import site as admin_site

    from apps.accounts.models import User

    model_admin = admin_site._registry[User]
    staff = make_user(role="admin")
    staff.user_permissions.add(*Permission.objects.filter(codename="change_user"))
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    person = make_user()
    request = RequestFactory().get("/")
    request.user = User.objects.get(pk=staff.pk)

    assert not model_admin.has_change_permission(request, boss)
    assert model_admin.has_change_permission(request, person)


# -- accounts/impersonation-survives-impersonator-revocation ------------------


def _impersonating(admin, person) -> APIClient:
    client = _api(admin)
    assert client.post(f"/api/v1/users/{person.pk}/impersonate").status_code == 200
    return client


def test_banning_the_admin_ends_their_impersonation(make_user):
    admin = make_user(role="admin")
    other_admin = make_user(role="admin")
    person = make_user()
    client = _impersonating(admin, person)

    ban_user(actor=other_admin, target=admin, reason="gone")

    assert client.get("/api/v1/me").status_code in (401, 403)


def test_demoting_the_admin_ends_their_impersonation(make_user):
    admin = make_user(role="admin")
    other_admin = make_user(role="admin")
    person = make_user()
    client = _impersonating(admin, person)

    set_role(actor=other_admin, target=admin, role="user")

    assert client.get("/api/v1/me").status_code in (401, 403)
    assert client.patch("/api/v1/me", {"display_name": "x"}).status_code in (401, 403)
    person.refresh_from_db()
    assert person.display_name != "x"


def test_stopping_impersonation_does_not_restore_a_removed_admin(make_user):
    from django.contrib.sessions.models import Session

    admin = make_user(role="admin")
    person = make_user()
    client = _impersonating(admin, person)
    # Simulate the middleware not having run yet: demote straight in the DB.
    type(admin).objects.filter(pk=admin.pk).update(role="user", is_staff=False)

    response = client.post("/api/v1/users/impersonate/stop")

    assert response.status_code in (401, 403)
    assert not any(
        str(s.get_decoded().get("_auth_user_id")) == str(admin.pk) for s in Session.objects.all()
    )


def test_impersonation_still_works_for_an_active_admin(make_user):
    admin = make_user(role="admin")
    person = make_user()
    client = _impersonating(admin, person)
    assert client.get("/api/v1/me").json()["id"] == person.pk


# -- apps/reviews/services.py:apply_ari_event:credit-ship-ignores-approve-transition


def _in_review(project, *, ari_id="ari_1"):
    Project.objects.filter(pk=project.pk).update(state=ProjectState.IN_REVIEW)
    project.refresh_from_db()
    return Review.objects.create(project=project, ari_id=ari_id, status=ReviewStatus.PENDING)


def _decision(project, event, *, ari_id="ari_1", minutes=None):
    payload = {"event": event, "external_id": str(project.pk), "id": ari_id}
    if minutes is not None:
        payload["review"] = {"approved_minutes": minutes}
    return payload


def test_an_approval_after_changes_does_not_pay(make_user):
    user = make_user()
    project = _project(user)
    _in_review(project)

    apply_ari_event(_decision(project, "review.changes"), delivery_id="d-1")
    result = apply_ari_event(_decision(project, "review.approved", minutes=600), delivery_id="d-2")

    project.refresh_from_db()
    assert not result.handled
    assert project.state == ProjectState.NEEDS_CHECKPOINT
    assert not LedgerEntry.objects.filter(project=project).exists()


def test_an_approval_of_a_project_in_review_still_pays(make_user):
    user = make_user()
    project = _project(user)
    _in_review(project)

    apply_ari_event(_decision(project, "review.approved", minutes=600), delivery_id="d-1")

    project.refresh_from_db()
    assert project.state == ProjectState.APPROVED
    assert LedgerEntry.objects.filter(project=project, kind=LedgerEntry.Kind.SHIP).count() == 1


def test_a_project_in_review_cannot_be_shipped_again(make_user):
    """Re-shipping used to run the Java check first, whose failure pulled the
    project out of review while Ari still held the submission."""
    user = make_user(slack_id="U1")
    project = _project(user)
    _in_review(project)

    with patch("apps.reviews.services.run_project_check") as check:
        with pytest.raises(ReviewError) as exc:
            submit_project(project, actor=user)
    check.assert_not_called()
    assert exc.value.code == "already_in_review"
    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW

    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")
    assert response.status_code >= 400
    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW


# -- projects/web-ship-relink-ignores-ledger-lock ------------------------------


def test_a_paid_project_keeps_its_hackatime_links(make_user):
    user = make_user()
    project = _project(user, state=ProjectState.NEEDS_CHECKPOINT)
    credit_ship(user=user, project=project, seconds=3600)

    with pytest.raises(HackatimeLinkError):
        set_hackatime_projects(project, ["filler"])
    assert list(project.hackatime_links.values_list("name", flat=True)) == ["engine"]


def test_the_web_ship_page_is_locked_for_a_paid_project(client, make_user):
    user = make_user()
    project = _project(user, state=ProjectState.NEEDS_CHECKPOINT)
    credit_ship(user=user, project=project, seconds=3600)
    client.force_login(user)

    options = [hackatime_client.HackatimeProject(name="filler", total_seconds=3600)]
    with patch("apps.web.views._hackatime_projects", return_value=(options, None)):
        response = client.post(
            f"/projects/{project.pk}/ship/",
            {
                "step": "details",
                "repo_url": project.repo_url,
                "demo_url": project.demo_url,
                "hackatime_projects": ["filler"],
            },
        )

    # The locked page is shown instead of the form being saved.
    assert response.status_code == 200

    assert list(project.hackatime_links.values_list("name", flat=True)) == ["engine"]
    with pytest.raises(ReviewError):
        submit_project(project, actor=user)


# -- apps/projects/views.py:ProjectViewSet.run_check:recheck-ignores-project-lock


@pytest.mark.parametrize("state", [ProjectState.IN_REVIEW, ProjectState.APPROVED])
def test_project_check_cannot_rewrite_a_shipped_project(make_user, state):
    user = make_user()
    project = _project(user, state=state)
    Project.objects.filter(pk=project.pk).update(total_seconds=3600)

    with patch("apps.projects.services.run_project_check") as check:
        check.return_value.as_dict.return_value = {}
        response = _api(user).post(f"/api/v1/projects/{project.pk}/check/")

    assert response.status_code == 409
    check.assert_not_called()
    project.refresh_from_db()
    assert project.total_seconds == 3600


# -- apps/projects/services.py:run_project_check:unthrottled-shared-github-quota


def test_project_check_api_is_rate_limited(make_user, settings):
    settings.RATE_LIMITS = {**settings.RATE_LIMITS, "project_check": (2, 3600)}
    user = make_user()
    project = _project(user)
    client = _api(user)

    with patch("apps.projects.views.services.run_project_check") as check:
        check.return_value.as_dict.return_value = {}
        codes = [client.post(f"/api/v1/projects/{project.pk}/check/").status_code for _ in range(3)]

    assert codes == [200, 200, 429]
    assert check.call_count == 2


def test_web_checks_step_is_rate_limited(client, make_user, settings):
    settings.RATE_LIMITS = {**settings.RATE_LIMITS, "project_check": (1, 3600)}
    user = make_user()
    project = _project(user)
    client.force_login(user)

    with patch("apps.web.views.run_project_check") as check:
        for _ in range(3):
            assert client.get(f"/projects/{project.pk}/ship/?step=checks").status_code == 200

    assert check.call_count == 1


# -- shop/admin-shopitem-image-bypasses-check_image_upload --------------------


def _admin_item_post(client, image):
    return client.post(
        "/django-admin/shop/shopitem/add/",
        {
            "name": "Sticker",
            "description": "",
            "price": "10",
            "hours_equivalent": "2",
            "stock": "5",
            "is_active": "on",
            "created_at_0": "2026-12-01",
            "created_at_1": "12:00:00",
            "image": image,
        },
    )


def test_django_admin_refuses_a_non_image_shop_picture(client, make_user, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    client.force_login(boss)

    evil = SimpleUploadedFile("x.html", b"<html><script>alert(1)</script></html>", "text/html")
    response = _admin_item_post(client, evil)

    assert response.status_code == 200  # form redisplayed with an error
    assert not ShopItem.objects.exists()


def test_django_admin_stores_a_real_picture_under_its_true_type(
    client, make_user, tmp_path, settings
):
    settings.MEDIA_ROOT = tmp_path
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    client.force_login(boss)

    response = _admin_item_post(client, SimpleUploadedFile("x.svg", PNG, "image/svg+xml"))

    errors = response.context["adminform"].form.errors if response.status_code == 200 else None
    assert response.status_code == 302, errors
    assert ShopItem.objects.get().image.name.endswith(".png")


# -- hackatime/identity-not-unique-across-accounts ---------------------------


@pytest.fixture(autouse=False)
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


def test_one_hackatime_account_links_to_one_account(make_user, _keys):
    first, second = make_user(), make_user()
    _connect(first, 4242)

    with pytest.raises(hackatime_services.IdentityInUse):
        _connect(second, 4242)
    assert not HackatimeAccount.objects.filter(user=second).exists()


def test_reconnecting_the_same_hackatime_account_still_works(make_user, _keys):
    user = make_user()
    _connect(user, 4242)
    account = _connect(user, 4242)
    assert account.hackatime_user_id == "4242"
