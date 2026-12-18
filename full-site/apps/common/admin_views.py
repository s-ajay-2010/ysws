"""Admin-only data endpoints."""

from __future__ import annotations

from django.db.models import Count
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsAdminRole
from apps.accounts.serializers import UserSerializer
from apps.ledger.models import LedgerEntry
from apps.ledger.serializers import LedgerEntrySerializer
from apps.projects.models import Project
from apps.projects.serializers import ProjectSerializer


class AdminUserListView(ListAPIView):
    permission_classes = [IsAuthenticated, IsAdminRole]
    serializer_class = UserSerializer
    queryset = User.objects.all().order_by("-id")


class AdminProjectListView(ListAPIView):
    permission_classes = [IsAuthenticated, IsAdminRole]
    serializer_class = ProjectSerializer
    queryset = Project.objects.select_related("user").all().order_by("-id")


class AdminLedgerListView(ListAPIView):
    permission_classes = [IsAuthenticated, IsAdminRole]
    serializer_class = LedgerEntrySerializer
    queryset = LedgerEntry.objects.select_related("user").all().order_by("-id")


class AdminSummaryView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request):
        return Response(
            {
                "users": User.objects.count(),
                "projects": Project.objects.count(),
                "ledger_entries": LedgerEntry.objects.count(),
                "projects_by_state": list(
                    Project.objects.values("state").annotate(count=Count("id"))
                ),
            }
        )
