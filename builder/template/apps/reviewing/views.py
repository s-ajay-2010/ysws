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
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsReviewer
from apps.ledger.payouts import active_events
from apps.reviewing import services
from apps.reviewing.models import ReviewPass, Stage
from apps.reviewing.serializers import ReviewPassDetailSerializer, ReviewPassSerializer

REVIEWER = [IsAuthenticated, IsReviewer]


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
            "stages": [{"key": s, "label": Stage(s).label} for s in spec.reviews.stages],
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
    if stage and stage not in Stage.values:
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
    return _act(request, pk, lambda: services.release(pk, request.user))


@api_view(["POST"])
@permission_classes(REVIEWER)
def decide_view(request, pk: int):
    data = request.data if isinstance(request.data, dict) else {}
    return _act(request, pk, lambda: services.decide(pk, request.user, data, request=request))


def panel_view(request):
    """The built-in reviewer panel (a page on top of the API above)."""
    from django.http import HttpResponseForbidden, HttpResponseRedirect
    from django.shortcuts import render
    from django.utils.http import urlencode

    _own_only()
    user = request.user
    if not user.is_authenticated:
        return HttpResponseRedirect("/api/v1/auth/login?" + urlencode({"next": "/review"}))
    if not (user.can_access and user.can_review):
        return HttpResponseForbidden("Only reviewers can open the review panel.")
    return render(request, "reviewing/panel.html")
