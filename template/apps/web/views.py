"""Server-rendered user-facing pages.

The site uses the same session authentication and models as the API. It is
deliberately a thin shell: add a view, template and URL here when a page is
needed, and keep state-changing business rules in the existing services.
"""

from __future__ import annotations

import hashlib
import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from apps.accounts.views import logout_view as api_logout_view
from apps.common.ratelimit import check_rate_limit
from apps.hackatime import services as hackatime_services
from apps.hackatime.client import HackatimeError, HackatimeProject
from apps.hackatime.models import HackatimeAccount
from apps.program.conf import live
from apps.projects.checks import CheckStatus
from apps.projects.models import HackatimeLink, Project
from apps.projects.services import (
    HackatimeLinkError,
    is_editable,
    run_project_check,
    set_hackatime_projects,
)
from apps.reviews.ari import AriError
from apps.reviews.services import ReviewError, submission_problems, submit_project
from apps.shop.models import Order, OrderState, ShopItem
from apps.shop.services import MAX_QUANTITY
from apps.web.forms import ProjectShipForm

logger = logging.getLogger(__name__)

# Human wording for the field names the ship service reports as missing.
REQUIREMENT_LABELS = {
    "repo_url": "A repository URL",
    "demo_url": "A demo or video URL",
    "email": "An email address on your Hack Club account",
    "slack_id": "A Slack ID on your Hack Club account",
    "hackatime": "At least one linked Hackatime project",
    "hackatime_time": "Hackatime time on the linked projects",
}


def _site_disabled(request: HttpRequest) -> HttpResponse | None:
    if getattr(settings, "SITE_DISABLED", False):
        return render(request, "web/site_disabled.html")
    return None


def index(request: HttpRequest) -> HttpResponse:
    """The public sign-in page, for everyone.

    It is shown even to signed-in users (they get there from links and old
    bookmarks); for them its Hack Club sign-in buttons go straight to /home
    instead of signing in again.
    """
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    return render(request, "web/home.html")


def home(request: HttpRequest) -> HttpResponse:
    """The signed-in home page: your projects. Visitors are sent to the sign-in page."""
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    if not request.user.is_authenticated:
        return redirect("web:index")
    projects = Project.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "web/projects.html", {"projects": projects})


def rsvp(request: HttpRequest) -> HttpResponse:
    """Public RSVP page, what the program
    is, how it works, and RSVP buttons to the external RSVP form."""
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    return render(
        request,
        "web/rsvp.html",
        {
            "rsvp_url": settings.RSVP_URL,
            # In RSVP-only mode the rest of the site isn't routed, so no nav links.
            "rsvp_only": getattr(settings, "RSVP_ONLY", False),
        },
    )


def shop(request: HttpRequest) -> HttpResponse:
    """The catalogue is public; buying goes through the shop API and needs sign-in."""
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    items = ShopItem.objects.filter(is_active=True)
    return render(request, "web/shop.html", {"items": items, "max_quantity": MAX_QUANTITY})


def docs(request: HttpRequest) -> HttpResponse:
    """The site's docs. Still being written, so for now it says so."""
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    return render(request, "web/docs.html")


@login_required
def orders(request: HttpRequest) -> HttpResponse:
    """The signed-in user's own orders, optionally filtered by state."""
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    mine = Order.objects.filter(user=request.user)
    qs = mine.select_related("item").order_by("-id")
    state = request.GET.get("state", "")
    if state in OrderState.values:
        qs = qs.filter(state=state)
    else:
        state = ""
    # The buyer sees "Waiting for fulfillment" for pending orders elsewhere on
    # this page, so the filter uses the same words.
    states = [
        (value, "Waiting for fulfillment" if value == OrderState.PENDING else label)
        for value, label in OrderState.choices
    ]
    context = {
        "orders": qs,
        "state": state,
        "states": states,
        "total": qs.count(),
        "filtered": bool(state),
        "has_any": mine.exists(),
    }
    return render(request, "web/orders.html", context)


# The three steps of shipping. They all live at /projects/<id>/ship/: GET picks
# the step with ?step=, and each step's form posts back to the same URL.
STEP_DETAILS, STEP_CHECKS, STEP_REVIEW = "details", "checks", "review"
STEPS = (
    (STEP_DETAILS, "Details"),
    (STEP_CHECKS, "Submission checks"),
    (STEP_REVIEW, "Review & submit"),
)

# Things the shipper confirms by hand on the checks step.
ACKNOWLEDGEMENTS = (
    (
        "ack_link",
        "You have an experienceable link (a URL where anyone can try your project now)",
        "",
    ),
    (
        "ack_shot",
        "Your project has a screenshot uploaded (if it's difficult to experience, add a video "
        "to your README)",
        "",
    ),
    ("ack_desc", "Your project description clearly explains what it does", ""),
    ("ack_ai", "AI use is declared in your project's README", ""),
    (
        "ack_readme",
        "My README is not AI generated.",
        "--50% of projects are rejected due to having an AI generated README.",
    ),
)

# Session key holding "the checks were passed and confirmed for this exact
# version of the project", so the review step can't be reached by URL alone.
_CHECKED_KEY = "ship.checked.{pk}"


def _ship_url(project: Project, step: str = STEP_DETAILS) -> str:
    url = reverse("web:ship_project", args=[project.pk])
    return url if step == STEP_DETAILS else f"{url}?step={step}"


def _fingerprint(project: Project) -> str:
    """Everything the review step shows; a change sends the shipper back to the checks."""
    links = sorted(project.hackatime_links.values_list("name", flat=True))
    parts = [
        project.name,
        project.description,
        project.repo_url,
        project.demo_url,
        project.cover.name,
        *links,
    ]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _hackatime_projects(request) -> tuple[list[HackatimeProject], str]:
    """The user's Hackatime projects since the cutoff, and a problem to show if any.

    Counted against the same per-user ``hackatime_sync`` budget as the JSON
    endpoint, so reloading the ship page can't call Hackatime without limit.
    """
    if not check_rate_limit(request, "hackatime_sync").allowed:
        return [], "rate_limited"
    try:
        return hackatime_services.list_projects(user=request.user), ""
    except hackatime_services.NotLinked:
        return [], "not_linked"
    except HackatimeError as exc:
        logger.warning("hackatime project list failed: %s", exc.code)
        return [], "unavailable"


def _check_rows(project: Project) -> list[dict]:
    """The automatic submission checks, in display order, from stored results."""
    missing = set(submission_problems(project))
    since = live.HACKATIME_START_DATE
    hours = (project.total_seconds or 0) / 3600
    status = project.check_status
    rows = [
        {
            "label": "Repository URL",
            "ok": "repo_url" not in missing,
            "detail": project.repo_url or "Add one on the details step.",
        },
        {
            "label": "Demo or video URL",
            "ok": "demo_url" not in missing,
            "detail": project.demo_url or "Add one on the details step.",
        },
        {
            "label": "Email on your Hack Club account",
            "ok": "email" not in missing,
            "detail": project.user.email or "Add one in Hack Club Auth, then sign in again.",
        },
        {
            "label": "Slack ID on your Hack Club account",
            "ok": "slack_id" not in missing,
            "detail": project.user.slack_id or "Link Slack in Hack Club Auth, then sign in again.",
        },
        {
            "label": "Hackatime projects linked",
            "ok": "hackatime" not in missing,
            "detail": ", ".join(project.hackatime_links.values_list("name", flat=True))
            or "Pick at least one on the details step.",
        },
        {
            "label": "Hackatime time" + (f" since {since.day} {since:%b %Y}" if since else ""),
            "ok": not missing & {"hackatime", "hackatime_time"},
            "detail": f"{hours:.1f} h" if hours else "No time logged on the linked projects.",
        },
        {
            "label": "Project rules check",
            "ok": status != CheckStatus.FAIL.value,
            "detail": {
                "pass": "Passed.",  # nosec B105 - a check result label, not a password
                "inconclusive": "No language data yet; a reviewer will check by hand.",
            }.get(status, "; ".join(project.check_reasons) or "Failed."),
        },
    ]
    return rows


def _ship_context(project: Project, step: str, **extra) -> dict:
    extra.setdefault(
        "links",
        [{"name": n, "hours": 0} for n in project.hackatime_links.values_list("name", flat=True)],
    )
    return {
        "total_hours": (project.total_seconds or 0) / 3600,
        "project": project,
        "step": step,
        "steps": STEPS,
        "step_index": [key for key, _ in STEPS].index(step) if step in dict(STEPS) else 0,
        "since": live.HACKATIME_START_DATE,
        **extra,
    }


def _details_form(request, project, data=None):
    """The details form, with Hackatime choices fetched for this user."""
    available, problem = _hackatime_projects(request)
    seconds = {p.name: p.total_seconds for p in available}
    linked = list(project.hackatime_links.values_list("name", flat=True))
    taken = dict(
        HackatimeLink.objects.filter(user=request.user)
        .exclude(project=project)
        .values_list("name", "project__name")
    )
    # Hackatime's list plus anything already linked here (it may have no time
    # since the cutoff, but the shipper must be able to see and untick it).
    names = [p.name for p in available] + [n for n in linked if n not in seconds]
    form = ProjectShipForm(data, instance=project, hackatime_choices=names, taken=set(taken))
    options = [
        {
            "name": n,
            "hours": seconds.get(n, 0) / 3600,
            "taken_by": taken.get(n, ""),
            "checked": n in (form["hackatime_projects"].value() or []),
        }
        for n in names
    ]
    return form, options, problem


@login_required
@require_http_methods(["GET", "POST"])
def ship_project(request: HttpRequest, project_id: int) -> HttpResponse:
    """Ship a project in three steps, all at this one URL.

    1. details - repo, demo and the Hackatime projects (saved on Continue);
    2. checks  - the automatic submission checks plus the shipper's confirmations;
    3. review  - everything that will be sent, then Submit.

    ``submit_project`` still owns the project check, the state transition and the
    Ari submission, so this view never touches ``project.state`` itself.
    """
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    project = get_object_or_404(
        Project.objects.select_related("user"), pk=project_id, user=request.user
    )

    if not is_editable(project):
        # In review, approved or paid: show what was sent, nothing to change.
        return render(
            request,
            "web/ship_project.html",
            _ship_context(project, STEP_REVIEW, locked=True, rows=_check_rows(project)),
        )

    if request.method == "POST":
        action = request.POST.get("step")
        if action == STEP_DETAILS:
            return _post_details(request, project)
        if action == STEP_CHECKS:
            return _post_checks(request, project)
        if action == "submit":
            return _post_submit(request, project)
        return redirect(_ship_url(project))

    step = request.GET.get("step", STEP_DETAILS)
    if step == STEP_CHECKS:
        if not project.hackatime_links.exists():
            messages.error(request, "Pick your Hackatime projects first.")
            return redirect(_ship_url(project))
        # Fresh results every time the checks are shown (GitHub, Hackatime),
        # unless this user has run too many lately: then show the last ones.
        if check_rate_limit(request, "project_check").allowed:
            run_project_check(project)
            project.refresh_from_db()
        else:
            messages.info(request, "Showing your last check results; try again in a while.")
        return render(
            request,
            "web/ship_project.html",
            _ship_context(project, STEP_CHECKS, rows=_check_rows(project), acks=ACKNOWLEDGEMENTS),
        )
    if step == STEP_REVIEW:
        if request.session.get(_CHECKED_KEY.format(pk=project.pk)) != _fingerprint(project):
            messages.error(request, "Go through the submission checks first.")
            return redirect(_ship_url(project, STEP_CHECKS))
        available, _ = _hackatime_projects(request)
        seconds = {p.name: p.total_seconds for p in available}
        links = [
            {"name": n, "hours": seconds.get(n, 0) / 3600}
            for n in project.hackatime_links.values_list("name", flat=True)
        ]
        return render(
            request,
            "web/ship_project.html",
            _ship_context(
                project, STEP_REVIEW, rows=_check_rows(project), links=links, acks=ACKNOWLEDGEMENTS
            ),
        )

    form, options, problem = _details_form(request, project)
    return render(
        request,
        "web/ship_project.html",
        _ship_context(project, STEP_DETAILS, form=form, options=options, hackatime=problem),
    )


def _post_details(request: HttpRequest, project: Project) -> HttpResponse:
    form, options, problem = _details_form(request, project, request.POST)
    if form.is_valid():
        try:
            with transaction.atomic():
                form.save()
                set_hackatime_projects(project, form.cleaned_data["hackatime_projects"])
        except HackatimeLinkError as exc:
            form.add_error("hackatime_projects", exc.message)
        else:
            return redirect(_ship_url(project, STEP_CHECKS))
    return render(
        request,
        "web/ship_project.html",
        _ship_context(project, STEP_DETAILS, form=form, options=options, hackatime=problem),
    )


def _post_checks(request: HttpRequest, project: Project) -> HttpResponse:
    rows = _check_rows(project)
    unticked = [label for name, label, _ in ACKNOWLEDGEMENTS if not request.POST.get(name)]
    if not all(row["ok"] for row in rows):
        messages.error(request, "Fix the failed checks before you continue.")
    elif unticked:
        messages.error(request, "Confirm every item in the checklist before you continue.")
    else:
        request.session[_CHECKED_KEY.format(pk=project.pk)] = _fingerprint(project)
        return redirect(_ship_url(project, STEP_REVIEW))
    return render(
        request,
        "web/ship_project.html",
        _ship_context(
            project,
            STEP_CHECKS,
            rows=rows,
            acks=ACKNOWLEDGEMENTS,
            ticked={name for name, _, _ in ACKNOWLEDGEMENTS if request.POST.get(name)},
        ),
    )


def _post_submit(request: HttpRequest, project: Project) -> HttpResponse:
    key = _CHECKED_KEY.format(pk=project.pk)
    if request.session.get(key) != _fingerprint(project):
        messages.error(request, "The project changed since the checks. Go through them again.")
        return redirect(_ship_url(project, STEP_CHECKS))

    limit = check_rate_limit(request, "project_ship")
    if not limit.allowed:
        messages.error(request, "Too many ship attempts. Please wait a few minutes and try again.")
        return redirect(_ship_url(project, STEP_REVIEW))

    try:
        result = submit_project(project, actor=request.user, request=request)
    except ReviewError as exc:
        missing = ", ".join(REQUIREMENT_LABELS.get(name, name) for name in exc.fields)
        messages.error(request, exc.message + (f" Missing: {missing}." if missing else ""))
        return redirect(_ship_url(project, STEP_CHECKS))
    except AriError as exc:
        logger.warning("ari submission failed from the site: %s", exc.code)
        messages.error(
            request, "The review service is unavailable right now. Please try again shortly."
        )
        return redirect(_ship_url(project, STEP_REVIEW))

    request.session.pop(key, None)
    if result.review is None:
        reasons = "; ".join(result.check.result.reasons) or "the rules were not met"
        messages.error(
            request,
            f"The project check did not pass, so the project was not shipped: {reasons}.",
        )
    else:
        messages.success(
            request, "Sent to the reviewers. Your dashboard shows the project as in review."
        )
    return redirect("web:home")


@login_required
def account_settings(request: HttpRequest) -> HttpResponse:
    """The signed-in user's account: saved address, Hack Club and Hackatime links.

    Nothing here is edited in place: the address and identity come from Hack
    Club Auth and Hackatime, so the page offers to reconnect each one, which
    refreshes what is stored.
    """
    if (disabled := _site_disabled(request)) is not None:
        return disabled
    user = request.user
    address = [
        ("Street", user.address_street),
        ("City", user.address_city),
        ("Region", user.address_region),
        ("Postal code", user.address_postal_code),
        ("Country", user.address_country),
    ]
    settings_url = reverse("web:settings")
    context = {
        "address": address,
        "has_address": any(value for _, value in address),
        "hackatime": HackatimeAccount.objects.filter(user=user).first(),
        "hackatime_configured": bool(live.HACKATIME_CLIENT_ID),
        "hca_reconnect_url": f"{reverse('auth:login')}?{urlencode({'next': settings_url})}",
        "hackatime_connect_url": (
            f"{reverse('hackatime:connect')}?{urlencode({'next': settings_url})}"
        ),
    }
    return render(request, "web/settings.html", context)


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Sign out through the API view, then return to the public page.

    Reusing the API logout keeps the session flush, audit event and rate limit
    in one place; only the response changes from 204 to a redirect.
    """
    response = api_logout_view(request)
    if response.status_code >= 400:
        return response
    return redirect("web:index")
