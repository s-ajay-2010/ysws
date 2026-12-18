from __future__ import annotations

from rest_framework import serializers

from apps.reviews.models import Review


class ReviewSerializer(serializers.ModelSerializer):
    """One project's current submission to Ari."""

    class Meta:
        model = Review
        fields = [
            "id",
            "ari_id",
            "status",
            "version",
            "approved_seconds",
            "last_event",
            "submitted_at",
            "decided_at",
        ]
        read_only_fields = fields
