"""Object- and role-level permissions.

Views declare intent (``IsReviewer``, ``IsSelfOrAdmin``); the decision and its
message live here so the 403/404 behaviour stays consistent.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class IsActiveUser(BasePermission):
    """The session belongs to a real, enabled, unbanned account."""

    message = "This account is disabled or banned."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.can_access)


class IsReviewer(BasePermission):
    """Reviewers and admins only."""

    message = "Reviewer access is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.can_access and user.can_review)


class IsAdminRole(BasePermission):
    """Admins only (role-based, independent of Django's is_staff)."""

    message = "Admin access is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.can_access and user.is_admin_role)


class IsSelfOrAdmin(BasePermission):
    """Object level: the owner, or an admin.

    Used for writes, where hiding the object would be misleading - a non-owner
    gets an explicit 403. Reads use a scoped queryset instead and return 404.
    """

    message = "You may only change your own account."

    def has_object_permission(self, request: Request, view: APIView, obj) -> bool:
        user = request.user
        if user is None or not user.is_authenticated:
            return False
        if getattr(user, "is_admin_role", False):
            return True
        return obj.pk == user.pk
