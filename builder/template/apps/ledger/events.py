"""Payout events: admin API, a public summary, and loading them from ysws.json.

* ``GET/POST /api/v1/admin/payout-events`` and ``PATCH/DELETE .../<id>`` (admins)
* ``GET /api/v1/payouts`` (anyone): multipliers in force and events running or
  coming up, so a frontend can show "2x hours this weekend!".
"""

from __future__ import annotations

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsAdminRole
from apps.ledger.models import PayoutEvent
from apps.program.conf import live


class PayoutEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayoutEvent
        fields = [
            "id",
            "name",
            "starts_at",
            "ends_at",
            "ship_multiplier",
            "reviewer_multiplier",
            "is_active",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        starts = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({"ends_at": "Must be after the start."})
        for key in ("ship_multiplier", "reviewer_multiplier"):
            value = attrs.get(key)
            if value is not None and not 0 <= value <= 10:
                raise serializers.ValidationError({key: "Must be between 0 and 10."})
        return attrs


ADMIN = [IsAuthenticated, IsAdminRole]


@api_view(["GET", "POST"])
@permission_classes(ADMIN)
def events_view(request):
    if request.method == "GET":
        return Response(PayoutEventSerializer(PayoutEvent.objects.all(), many=True).data)
    serializer = PayoutEventSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes(ADMIN)
def event_view(request, pk: int):
    event = get_object_or_404(PayoutEvent, pk=pk)
    if request.method == "DELETE":
        event.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    serializer = PayoutEventSerializer(event, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(["GET"])
@permission_classes([AllowAny])
def payouts_view(request):
    spec = settings.YSWS
    m = spec.multipliers
    now = timezone.now()
    events = (
        PayoutEvent.objects.filter(is_active=True, ends_at__gt=now)
        if m.events
        else PayoutEvent.objects.none()
    )
    return Response(
        {
            "currency_per_hour": live.CURRENCY_PER_HOUR,
            "max_hours_per_project": live.MAX_HOURS_PER_PROJECT,
            "review_mode": spec.reviews.mode,
            "review_stages": list(spec.reviews.stages) if spec.own_reviews else [],
            "multipliers": {
                "quality": {
                    "enabled": m.quality.enabled,
                    "min": m.quality.min,
                    "max": m.quality.max,
                },
                "first_ship": {
                    "enabled": m.first_ship.enabled,
                    "multiplier": m.first_ship.multiplier,
                },
                "streak": {"enabled": m.streak.enabled, "step": m.streak.step, "max": m.streak.max},
                "events": m.events,
            },
            "reviewer_pay": {
                "enabled": spec.reviewer_pay.enabled,
                "per_review": spec.reviewer_pay.per_review,
            },
            "events": [
                {**PayoutEventSerializer(e).data, "running": e.starts_at <= now}
                for e in events[:20]
            ],
        }
    )


def load_spec_events(**_kwargs) -> None:
    """Create the events listed in ysws.json (once each; edits in the API stay)."""
    for spec in settings.YSWS.events:
        PayoutEvent.objects.get_or_create(
            name=spec.name,
            starts_at=spec.starts_at,
            defaults={
                "ends_at": spec.ends_at,
                "ship_multiplier": spec.ship_multiplier,
                "reviewer_multiplier": spec.reviewer_multiplier,
            },
        )
