"""currency ledger API: a person's own rows and their balance."""

from __future__ import annotations

from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsActiveUser
from apps.common.pagination import DefaultCursorPagination
from apps.ledger import services
from apps.ledger.models import LedgerEntry
from apps.ledger.serializers import LedgerEntrySerializer


class LedgerEntryViewSet(viewsets.ReadOnlyModelViewSet):
    """Append-only ledger rows: your own, or anyone's if you are an admin."""

    serializer_class = LedgerEntrySerializer
    permission_classes = [IsAuthenticated, IsActiveUser]
    pagination_class = DefaultCursorPagination

    def get_queryset(self):
        queryset = LedgerEntry.objects.select_related("project")
        user = self.request.user
        # ?mine=1 lets an admin read their own wallet like anyone else.
        if user.is_admin_role and self.request.query_params.get("mine") != "1":
            return queryset
        return queryset.filter(user=user)

    @action(detail=False, methods=["get"])
    def balance(self, request):
        """The signed sum of the caller's ledger rows."""
        return Response({"balance": services.balance_for(request.user)})
