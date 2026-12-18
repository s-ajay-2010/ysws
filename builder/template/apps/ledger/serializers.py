from __future__ import annotations

from rest_framework import serializers

from apps.ledger.models import LedgerEntry


class LedgerEntrySerializer(serializers.ModelSerializer):
    """One ledger row. ``amount`` is signed: negative rows are spending."""

    project = serializers.IntegerField(source="project_id", read_only=True)

    class Meta:
        model = LedgerEntry
        fields = [
            "id",
            "kind",
            "amount",
            "seconds",
            "multiplier",
            "details",
            "reason",
            "project",
            "created_at",
        ]
        read_only_fields = fields
