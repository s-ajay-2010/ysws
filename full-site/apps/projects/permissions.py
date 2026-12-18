"""Object-level project permissions.

Reads and re-checks are allowed for the owner and any reviewer; changes are
allowed for the owner (or an admin) only. ``IsActiveUser`` has already rejected
disabled and banned accounts by the time these run.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class IsProjectOwnerOrReviewer(BasePermission):
    """The project's owner, or a reviewer looking at the queue."""

    message = "You may only access your own projects."

    def has_object_permission(self, request: Request, view: APIView, obj) -> bool:
        user = request.user
        return bool(user.is_authenticated and (user.can_review or obj.user_id == user.pk))


class IsProjectOwner(BasePermission):
    """The project's owner, or an admin."""

    message = "You may only change your own project."

    def has_object_permission(self, request: Request, view: APIView, obj) -> bool:
        user = request.user
        return bool(user.is_authenticated and (user.is_admin_role or obj.user_id == user.pk))
