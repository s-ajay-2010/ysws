"""Reviewer API for the own review pipeline, mounted at /api/v1/review/.

* ``GET  queue[?stage=fraud|first_pass|second_pass]`` - what you can work on now
* ``GET  passes/<id>`` - one pass with the project, flags and earlier passes
* ``POST passes/<id>/claim`` and ``.../release``
* ``POST passes/<id>/decide`` - ``{"decision": "approve"|"changes"|"reject",
  "notes", "approved_seconds", "quality"}``
* ``GET  config`` - stages, quality range, reviewer pay: what a panel needs

Every endpoint is for reviewers (and admins) only, and 404s when the program
reviews through Ari.
"""

from __future__ import annotations

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsReviewer, is_impersonating
from apps.ledger.payouts import active_events
from apps.reviewing import nda, services
from apps.reviewing.models import ReviewPass
from apps.reviewing.serializers import ReviewPassDetailSerializer, ReviewPassSerializer

NDA_REQUIRED = (
    "Sign the current Hack Club NDA before reviewing. Once it's signed, reload this page."
)


class NdaServiceDown(APIException):
    status_code = 503
    default_detail = "The NDA check isn't answering right now, so reviewing is paused."
    default_code = "nda_unavailable"


class SignedNda(BasePermission):
    """Reviewers must have signed the Hack Club NDA (``reviews.require_nda``)."""

    message = NDA_REQUIRED
    code = "nda_required"

    def has_permission(self, request, view) -> bool:
        if not settings.YSWS.reviews.require_nda:
            return True
        try:
            return nda.has_signed(request.user)
        except nda.NdaUnavailable:
            raise NdaServiceDown(
                {"detail": NdaServiceDown.default_detail, "code": "nda_unavailable"}
            ) from None


REVIEWER = [IsAuthenticated, IsReviewer, SignedNda]


def _own_only() -> None:
    if not settings.YSWS.own_reviews:
        raise Http404("This program reviews through Ari.")


def _error(exc: services.PipelineError) -> Response:
    body = {"detail": exc.message, "code": exc.code}
    if exc.field:
        body["errors"] = {exc.field: exc.message}
    return Response(body, status=exc.status)


@api_view(["GET"])
@permission_classes(REVIEWER)
def config_view(request):
    _own_only()
    spec = settings.YSWS
    q = spec.multipliers.quality
    return Response(
        {
            "require_nda": spec.reviews.require_nda,
            "stages": [
                {"key": s.key, "label": s.label, "kind": s.kind, "admins_only": s.admins_only}
                for s in spec.reviews.stage_specs
            ],
            "claim_minutes": spec.reviews.claim_minutes,
            "draft_minutes": spec.reviews.draft_minutes,
            "quality": {"enabled": q.enabled, "min": q.min, "max": q.max, "default": q.default},
            "reviewer_pay": {
                "enabled": spec.reviewer_pay.enabled,
                "per_review": spec.reviewer_pay.per_review,
            },
            "events": [
                {
                    "name": e.name,
                    "ends_at": e.ends_at,
                    "ship_multiplier": e.ship_multiplier,
                    "reviewer_multiplier": e.reviewer_multiplier,
                }
                for e in active_events()
            ],
        }
    )


@api_view(["GET"])
@permission_classes(REVIEWER)
def queue_view(request):
    _own_only()
    stage = request.query_params.get("stage") or None
    if stage and stage not in settings.YSWS.reviews.stages:
        return Response(
            {"detail": "Unknown stage.", "code": "invalid"}, status=status.HTTP_400_BAD_REQUEST
        )
    passes = services.queue_for(request.user, stage=stage)
    return Response(ReviewPassSerializer(passes, many=True).data)


@api_view(["GET"])
@permission_classes(REVIEWER)
def pass_view(request, pk: int):
    _own_only()
    review_pass = get_object_or_404(
        ReviewPass.objects.select_related("project", "project__user", "reviewer"), pk=pk
    )
    if review_pass.project.user_id == request.user.pk:
        raise Http404
    return Response(ReviewPassDetailSerializer(review_pass).data)


def _act(request, pk: int, action):
    _own_only()
    try:
        review_pass = action()
    except services.PipelineError as exc:
        return _error(exc)
    review_pass.refresh_from_db()
    return Response(ReviewPassDetailSerializer(review_pass).data)


@api_view(["POST"])
@permission_classes(REVIEWER)
def claim_view(request, pk: int):
    return _act(request, pk, lambda: services.claim(pk, request.user))


@api_view(["POST"])
@permission_classes(REVIEWER)
def release_view(request, pk: int):
    """Hand a review back. ``{"draft": {...}}`` keeps your unsaved review first
    (the panel sends it when its tab closes)."""
    data = request.data if isinstance(request.data, dict) else {}
    draft = data.get("draft")
    if isinstance(draft, dict) and services.draft_ttl() is not None:
        try:
            services.save_draft(pk, request.user, draft)
        except services.PipelineError:
            pass  # not held any more: the release below says so
    return _act(request, pk, lambda: services.release(pk, request.user))


@api_view(["GET", "PUT", "DELETE"])
@permission_classes(REVIEWER)
def draft_view(request, pk: int):
    """Your unsaved review of a pass: ``{hours, quality, notes}``, or ``null``."""
    _own_only()
    if request.method == "GET":
        draft = services.get_draft(pk, request.user)
    elif request.method == "DELETE":
        services.ReviewDraft.objects.filter(review_pass_id=pk, reviewer=request.user).delete()
        draft = None
    else:
        try:
            draft = services.save_draft(pk, request.user, request.data)
        except services.PipelineError as exc:
            return _error(exc)
    if draft is None:
        return Response({"draft": None})
    return Response({"draft": {**draft.data, "updated_at": draft.updated_at}})


@api_view(["POST"])
@permission_classes(REVIEWER)
def decide_view(request, pk: int):
    data = request.data if isinstance(request.data, dict) else {}
    return _act(request, pk, lambda: services.decide(pk, request.user, data, request=request))


def panel_view(request):
    """The built-in reviewer panel (a page on top of the API above)."""
    from django.http import HttpResponse, HttpResponseForbidden, HttpResponseRedirect
    from django.shortcuts import render
    from django.utils.http import urlencode

    _own_only()
    user = request.user
    if not user.is_authenticated:
        return HttpResponseRedirect("/api/v1/auth/login?" + urlencode({"next": "/review"}))
    if not (user.can_access and user.can_review) or is_impersonating(request):
        return HttpResponseForbidden("Only reviewers can open the review panel.")
    if settings.YSWS.reviews.require_nda:
        try:
            signed = nda.has_signed(user)
        except nda.NdaUnavailable:
            return HttpResponse(
                NdaServiceDown.default_detail, status=503, content_type="text/plain"
            )
        if not signed:
            return HttpResponseForbidden(NDA_REQUIRED)
    return render(request, "reviewing/panel.html")
