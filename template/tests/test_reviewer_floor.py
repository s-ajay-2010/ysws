"""Reviewers can't be removed below the number of review stages.

Each review stage needs a different reviewer, so the pipeline needs at least
that many people who can review (reviewers and admins, active, not banned).
"""

from __future__ import annotations

import pytest
from django.core.exceptions import PermissionDenied

from apps.accounts.roles import TooFewReviewers, ban_user, set_reviewer, set_role
from config.spec import parse_spec
from tests.test_panel import _user_post

pytestmark = pytest.mark.django_db


@pytest.fixture
def two_stages(settings):
    # first_pass + second_pass: two review stages, so two reviewers needed.
    settings.YSWS = parse_spec(
        {"reviews": {"mode": "own", "stages": ["fraud", "first_pass", "second_pass"]}}
    )


def test_unflagging_the_last_needed_reviewer_is_refused(two_stages, make_user):
    admin = make_user(role="admin")  # admins review too: one of the two
    reviewer = make_user(is_reviewer=True)
    with pytest.raises(TooFewReviewers):
        set_reviewer(actor=admin, target=reviewer, is_reviewer=False)
    reviewer.refresh_from_db()
    assert reviewer.is_reviewer
    # With a third person it goes through.
    make_user(is_reviewer=True)
    set_reviewer(actor=admin, target=reviewer, is_reviewer=False)
    reviewer.refresh_from_db()
    assert not reviewer.is_reviewer


def test_demoting_an_admin_counts_too(two_stages, make_user):
    acting = make_user(role="admin")
    other_admin = make_user(role="admin")
    with pytest.raises(TooFewReviewers):
        set_role(actor=acting, target=other_admin, role="user")
    # Still a reviewer after the demotion: nothing is lost, so it's allowed.
    other_admin.is_reviewer = True
    other_admin.save(update_fields=["is_reviewer"])
    set_role(actor=acting, target=other_admin, role="user")


def test_a_ban_always_goes_through(two_stages, make_user):
    admin = make_user(role="admin")
    reviewer = make_user(is_reviewer=True)
    ban_user(actor=admin, target=reviewer, reason="abuse")
    reviewer.refresh_from_db()
    assert reviewer.is_banned


def test_no_limit_without_own_reviews(settings, make_user):
    settings.YSWS = parse_spec({"reviews": {"mode": "ari"}})
    admin = make_user(role="admin")
    reviewer = make_user(is_reviewer=True)
    set_reviewer(actor=admin, target=reviewer, is_reviewer=False)


def test_the_panel_refuses_with_a_message(two_stages, client, make_user):
    admin = make_user(role="admin")
    client.force_login(admin)
    reviewer = make_user(is_reviewer=True)
    client.post("/admin/users/", _user_post(reviewer, is_reviewer=None))
    reviewer.refresh_from_db()
    assert reviewer.is_reviewer
    client.post("/admin/users/", _user_post(reviewer, is_active=""))
    reviewer.refresh_from_db()
    assert reviewer.is_active


def test_the_api_answers_409(two_stages, client, make_user):
    acting = make_user(role="admin")
    other_admin = make_user(role="admin")
    client.force_login(acting)
    response = client.post(
        f"/api/v1/users/{other_admin.pk}/role", {"role": "user"}, content_type="application/json"
    )
    assert response.status_code == 409 and response.json()["code"] == "too_few_reviewers"


def test_django_admin_form_shows_the_problem(two_stages, make_user):
    from apps.accounts.admin import UserAdminForm

    make_user(role="admin")
    reviewer = make_user(is_reviewer=True)
    form = UserAdminForm(instance=reviewer)
    data = {
        f: form.initial.get(f)
        for f in form.fields
        if form.initial.get(f) is not None and f not in ("groups", "user_permissions")
    }
    data["is_reviewer"] = False
    bound = UserAdminForm(data=data, instance=reviewer)
    assert not bound.is_valid()
    assert any("Add a reviewer first" in e for e in bound.non_field_errors())


def test_refusal_is_a_permission_error():
    assert issubclass(TooFewReviewers, PermissionDenied)


def test_the_panel_judges_the_whole_edit(two_stages, client, make_user):
    # Demoting an admin while making them a reviewer keeps them reviewing:
    # judged as one change, it goes through.
    acting = make_user(role="admin")
    other_admin = make_user(role="admin")
    client.force_login(acting)
    client.post("/admin/users/", _user_post(other_admin, role="user", is_reviewer="on"))
    other_admin.refresh_from_db()
    assert other_admin.role == "user" and other_admin.is_reviewer
