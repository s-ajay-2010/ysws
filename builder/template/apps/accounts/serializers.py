"""Account serializers: explicit fields, no wildcards."""

from __future__ import annotations

from collections.abc import Mapping

from rest_framework import serializers

from apps.accounts.models import User, UserRole

# Everything except display_name is owned by Hack Club Auth, roles or the
# system. Attempts to write them are rejected loudly instead of being ignored.
_WRITABLE_FIELDS = frozenset({"display_name"})


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id",
            "hca_id",
            "display_name",
            "email",
            "slack_id",
            "role",
            "is_reviewer",
            "is_eligible",
            "verification_status",
            "is_banned",
            "is_active",
            "date_joined",
            "last_login",
        )
        read_only_fields = tuple(field for field in fields if field not in _WRITABLE_FIELDS)
        extra_kwargs = {
            "display_name": {"allow_blank": False, "max_length": 150, "trim_whitespace": True},
        }

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            protected = sorted(set(data.keys()) - _WRITABLE_FIELDS)
            if protected:
                raise serializers.ValidationError(
                    {field: ["This field is read-only."] for field in protected}
                )
        return super().to_internal_value(data)


class RoleChangeSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=UserRole.choices)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class BanSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, allow_blank=False, trim_whitespace=True)
