"""Projects API."""

from __future__ import annotations

import logging

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsActiveUser
from apps.common.images import check_image_upload
from apps.common.pagination import DefaultCursorPagination
from apps.common.ratelimit import ScopedRateThrottle, check_rate_limit
from apps.hackatime import services as hackatime_services
from apps.hackatime.client import HackatimeError
from apps.projects import services
from apps.projects.models import Project
from apps.projects.permissions import IsProjectOwner, IsProjectOwnerOrReviewer
from apps.projects.serializers import ProjectSerializer
from apps.reviewing.nda import reviewer_cleared
from apps.reviews.ari import AriError
from apps.reviews.serializers import ReviewSerializer
from apps.reviews.services import ReviewError, submit_project

logger = logging.getLogger(__name__)


class ShipThrottle(ScopedRateThrottle):
    """Ships are expensive: each one runs a project check and an Ari submission."""

    scope = "project_ship"


class ProjectCheckThrottle(ScopedRateThrottle):
    """Each project check calls GitHub with the shared token, so one user can't
    spend everyone's quota."""

    scope = "project_check"


# Writes that only the project's owner may make.
_OWNER_ACTIONS = ("update", "partial_update", "destroy", "ship", "cover", "hackatime")


def _locked(project: Project) -> Response | None:
    """A 409 when ``project`` was sent for review and can't change, else ``None``.

    Mirrors the ship page: once a project is with the reviewers or approved,
    what they saw stays fixed. A project that was ever paid can't change either,
    so its Hackatime links (and the hours they stand for) can't be freed.
    """
    if services.is_editable(project):
        return None
    return Response(
        {
            "detail": "This project was shipped, so it can't be changed or deleted.",
            "code": "project_locked",
        },
        status=status.HTTP_409_CONFLICT,
    )


class ProjectViewSet(viewsets.ModelViewSet):
    """A user's projects. Reviewers see every project; owners see their own."""

    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    pagination_class = DefaultCursorPagination

    def get_permissions(self):
        if self.action in ("list", "create"):
            return [IsAuthenticated(), IsActiveUser()]
        if self.action in _OWNER_ACTIONS:
            return [IsAuthenticated(), IsActiveUser(), IsProjectOwner()]
        return [IsAuthenticated(), IsActiveUser(), IsProjectOwnerOrReviewer()]

    def get_queryset(self):
        # Everyone's projects only for admins, and for reviewers who are cleared
        # to see participant data (signed NDA when the program requires one).
        queryset = Project.objects.select_related("user")
        user = self.request.user
        return queryset if reviewer_cleared(user) else queryset.filter(user=user)

    def get_object(self):
        """Writes answer 403 for someone else's project; reads hide it as 404."""
        if self.action in _OWNER_ACTIONS:
            project = get_object_or_404(
                Project.objects.select_related("user"), pk=self.kwargs["pk"]
            )
            self.check_object_permissions(self.request, project)
            return project
        return super().get_object()

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def update(self, request, *args, **kwargs):
        if (refused := _locked(self.get_object())) is not None:
            return refused
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if (refused := _locked(self.get_object())) is not None:
            return refused
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def cover(self, request, pk=None):
        """Set (multipart ``cover`` file) or remove (DELETE) the project's cover picture."""
        project = self.get_object()
        if (refused := _locked(project)) is not None:
            return refused
        old = project.cover.name
        if request.method == "DELETE":
            project.cover = ""
        else:
            upload = request.FILES.get("cover")
            if upload is None:
                return Response(
                    {"detail": "Attach the picture as 'cover'.", "code": "cover_missing"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                project.cover = check_image_upload(upload, stem="cover")
            except ValidationError as exc:
                return Response(
                    {"detail": exc.messages[0], "code": "cover_invalid"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        with transaction.atomic():
            project.save(update_fields=["cover", "updated_at"])
            if old and old != project.cover.name:
                # Drop the replaced file only once the new name is committed.
                storage = project.cover.storage
                transaction.on_commit(lambda: storage.delete(old))
        return Response(self.get_serializer(project).data)

    @action(detail=True, methods=["put"], url_path="hackatime")
    def hackatime(self, request, pk=None):
        """Link exactly ``{"names": [...]}`` of the owner's Hackatime projects.

        Every name must be one of the owner's own Hackatime projects, and none
        may already count towards another of their projects.
        """
        project = self.get_object()
        if (refused := _locked(project)) is not None:
            return refused
        names = request.data.get("names") if isinstance(request.data, dict) else None
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            return Response(
                {"detail": "Send names as a list of strings.", "code": "invalid"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not check_rate_limit(request, "hackatime_sync").allowed:
            return Response(
                {"detail": "Too many Hackatime lookups; try again later.", "code": "rate_limited"},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        try:
            # The owner's own Hackatime projects, even when an admin acts for them.
            available = {p.name for p in hackatime_services.list_projects(user=project.user)}
        except hackatime_services.NotLinked:
            return Response(
                {"detail": "Connect Hackatime first.", "code": "hackatime_not_linked"},
                status=status.HTTP_409_CONFLICT,
            )
        except HackatimeError:
            return Response(
                {"detail": "Hackatime isn't answering right now.", "code": "hackatime_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        unknown = sorted({n.strip() for n in names} - available - {""})
        if unknown:
            return Response(
                {
                    "detail": f'"{unknown[0]}" is not one of your Hackatime projects.',
                    "code": "invalid",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            services.set_hackatime_projects(project, names)
        except services.HackatimeLinkError as exc:
            return Response(
                {"detail": exc.message, "code": "invalid"}, status=status.HTTP_400_BAD_REQUEST
            )
        project.refresh_from_db()
        return Response(self.get_serializer(project).data)

    @action(
        detail=True, methods=["post"], url_path="check", throttle_classes=[ProjectCheckThrottle]
    )
    def run_check(self, request, pk=None):
        """Re-run the project check and store its verdict.

        Not once the project was shipped: the stored hours and verdict are what
        the reviewers saw, and must not change under them.
        """
        project = self.get_object()
        if (refused := _locked(project)) is not None:
            return refused
        return Response(services.run_project_check(project).as_dict())

    @action(detail=True, methods=["post"], url_path="ship", throttle_classes=[ShipThrottle])
    def ship(self, request, pk=None):
        """Send a ready or checkpointed project to Ari for review."""
        try:
            result = submit_project(self.get_object(), actor=request.user, request=request)
        except ReviewError as exc:
            body = {"detail": exc.message, "code": exc.code}
            if exc.fields:
                body["fields"] = exc.fields
            return Response(body, status=exc.status)
        except AriError as exc:
            logger.warning("ari submission failed: %s", exc.code)
            return Response(
                {"detail": exc.message, "code": "review_unavailable"},
                status=exc.status_code or status.HTTP_502_BAD_GATEWAY,
            )

        data = {"state": result.state, "check": result.check.as_dict()}
        if result.review is not None:
            data["review"] = ReviewSerializer(result.review).data
        return Response(data)
