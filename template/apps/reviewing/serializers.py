from __future__ import annotations

from rest_framework import serializers

from apps.projects import fields as ship_fields
from apps.reviewing.models import ReviewPass
from apps.reviewing.services import claim_expired, claim_ttl


def _person(user) -> dict | None:
    if user is None:
        return None
    return {"id": user.pk, "name": user.display_name or f"user {user.pk}"}


class ReviewPassSerializer(serializers.ModelSerializer):
    stage_label = serializers.CharField(source="get_stage_display", read_only=True)
    stage_kind = serializers.CharField(source="kind", read_only=True)
    reviewer = serializers.SerializerMethodField()
    project = serializers.SerializerMethodField()
    flags = serializers.SerializerMethodField()
    claim_expires_at = serializers.SerializerMethodField()
    claim_expired = serializers.SerializerMethodField()

    class Meta:
        model = ReviewPass
        fields = [
            "id",
            "round",
            "stage",
            "stage_label",
            "stage_kind",
            "position",
            "status",
            "reviewer",
            "claimed_at",
            "claim_expires_at",
            "claim_expired",
            "decision",
            "notes",
            "approved_seconds",
            "quality",
            "opened_at",
            "decided_at",
            "project",
            "flags",
        ]
        read_only_fields = fields

    def get_reviewer(self, obj):
        return _person(obj.reviewer)

    def get_project(self, obj):
        p = obj.project
        return {
            "id": p.pk,
            "name": p.name,
            "description": p.description,
            "repo_url": p.repo_url,
            "demo_url": p.demo_url,
            "total_seconds": p.total_seconds,
            "check_status": p.check_status,
            "check_reasons": p.check_reasons,
            "language_ratio": p.language_ratio,
            "source_files": p.source_files,
            "hackatime_projects": list(p.hackatime_links.values_list("name", flat=True)),
            "maker": _person(p.user),
            "fields": ship_fields.describe(p),
        }

    def get_flags(self, obj):
        review = getattr(obj.project, "review", None)
        return list(review.flags) if review is not None and review.version == obj.round else []

    def get_claim_expires_at(self, obj):
        return obj.claimed_at + claim_ttl() if obj.claimed_at else None

    def get_claim_expired(self, obj):
        return claim_expired(obj)


class ReviewPassDetailSerializer(ReviewPassSerializer):
    history = serializers.SerializerMethodField()

    class Meta(ReviewPassSerializer.Meta):
        fields = [*ReviewPassSerializer.Meta.fields, "history"]
        read_only_fields = fields

    def get_history(self, obj):
        others = ReviewPass.objects.filter(project=obj.project).exclude(pk=obj.pk)
        return [
            {
                "round": p.round,
                "stage": p.stage,
                "stage_label": p.get_stage_display(),
                "status": p.status,
                "decision": p.decision,
                "notes": p.notes,
                "approved_seconds": p.approved_seconds,
                "quality": p.quality,
                "reviewer": _person(p.reviewer),
                "decided_at": p.decided_at,
            }
            for p in others.select_related("reviewer").order_by("round", "position")
        ]
