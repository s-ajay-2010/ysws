from __future__ import annotations

from rest_framework import serializers

from apps.hackatime.models import HackatimeAccount


class HackatimeAccountSerializer(serializers.ModelSerializer):
    has_token = serializers.BooleanField(read_only=True)

    class Meta:
        model = HackatimeAccount
        fields = [
            "id",
            "hackatime_user_id",
            "scopes",
            "github_username",
            "trust_level",
            "has_token",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
