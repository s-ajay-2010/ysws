from __future__ import annotations

from urllib.parse import urlparse

from rest_framework import serializers

from apps.integrations.github import GitHubError, parse_repo_url
from apps.projects.fields import clean_extra
from apps.projects.models import Project


class ProjectSerializer(serializers.ModelSerializer):
    """A project.

    Owners may write ``name``, ``description``, ``repo_url`` and ``demo_url``;
    everything else is derived by the server. Hackatime projects are linked on
    the ship page (``apps.projects.services.set_hackatime_projects``).
    """

    user = serializers.IntegerField(source="user_id", read_only=True)
    cover_url = serializers.SerializerMethodField()
    hackatime_projects = serializers.SlugRelatedField(
        source="hackatime_links", slug_field="name", many=True, read_only=True
    )

    class Meta:
        model = Project
        fields = [
            "id",
            "user",
            "name",
            "description",
            "repo_url",
            "demo_url",
            "extra",
            "hackatime_projects",
            "cover_url",
            "state",
            "check_status",
            "check_reasons",
            "language_ratio",
            "total_seconds",
            "source_files",
            "total_files",
            "last_checked_at",
            "reviewer_notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "user",
            "state",
            "check_status",
            "check_reasons",
            "language_ratio",
            "total_seconds",
            "source_files",
            "total_files",
            "last_checked_at",
            "reviewer_notes",
            "created_at",
            "updated_at",
        ]

    def get_cover_url(self, project: Project) -> str | None:
        """Where the cover picture is served from; set via ``POST .../cover/``."""
        return project.cover.url if project.cover else None

    def validate_extra(self, value):
        current = self.instance.extra if self.instance is not None else {}
        try:
            return clean_extra(value, current)
        except ValueError as exc:
            raise serializers.ValidationError(exc.args[0]) from None

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name is required.")
        return value

    def validate_repo_url(self, value: str) -> str:
        """Reject anything that is not a github.com repository, and store it canonically."""
        if not value:
            return ""
        try:
            ref = parse_repo_url(value)
        except GitHubError as exc:
            raise serializers.ValidationError(exc.message) from exc
        return f"https://github.com/{ref.slug}"

    def validate_demo_url(self, value: str) -> str:
        """Ari needs an http(s) demo link; store it trimmed."""
        value = (value or "").strip()
        if not value:
            return ""
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise serializers.ValidationError("Demo URL must be an http or https link.")
        return value
