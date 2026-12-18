"""Shop API: the catalogue and a teen's own orders."""

from __future__ import annotations

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsActiveUser, IsAdminRole
from apps.common.pagination import DefaultCursorPagination
from apps.common.ratelimit import ScopedRateThrottle
from apps.shop import services
from apps.shop.models import Order, ShopItem
from apps.shop.serializers import (
    OrderCreateSerializer,
    OrderFulfillSerializer,
    OrderSerializer,
    ShopItemSerializer,
)
from apps.shop.services import ShopError


class OrderThrottle(ScopedRateThrottle):
    """Orders move currency, so they are limited per account."""

    scope = "shop_order"


def _error(exc: ShopError) -> Response:
    body = {"detail": exc.message, "code": exc.code}
    if exc.fields:
        body["fields"] = exc.fields
    return Response(body, status=exc.status)


class ShopItemViewSet(viewsets.ReadOnlyModelViewSet):
    """Active items only; stock and price are maintained by admins.

    Public, like the server-rendered /shop/ page: buying still needs sign-in.
    """

    queryset = ShopItem.objects.filter(is_active=True)
    serializer_class = ShopItemSerializer
    permission_classes = [AllowAny]
    pagination_class = DefaultCursorPagination


class OrderViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Place orders, then cancel, fulfil or refund them.

    Buyers place and see their own orders. Only admins cancel, fulfil and
    refund, and they see every order.
    """

    serializer_class = OrderSerializer
    pagination_class = DefaultCursorPagination

    def get_permissions(self):
        if self.action in ("cancel", "fulfill", "refund"):
            return [IsAuthenticated(), IsAdminRole()]
        return [IsAuthenticated(), IsActiveUser()]

    def get_throttles(self):
        if self.action == "create":
            return [OrderThrottle()]
        return []

    def get_queryset(self):
        queryset = Order.objects.select_related("item", "user")
        user = self.request.user
        if user.is_admin_role:
            return queryset
        return queryset.filter(user=user)

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = services.create_order(
                user=request.user,
                item_id=serializer.validated_data["item_id"],
                quantity=serializer.validated_data["quantity"],
                idempotency_key=request.headers.get("Idempotency-Key"),
                request=request,
            )
        except ShopError as exc:
            return _error(exc)
        return Response(
            OrderSerializer(result.order).data,
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Admin: call off an unfulfilled order; the currency and stock go back."""
        try:
            order = services.cancel_order(self.get_object(), actor=request.user, request=request)
        except ShopError as exc:
            return _error(exc)
        return Response(OrderSerializer(order).data)

    @action(detail=True, methods=["post"])
    def fulfill(self, request, pk=None):
        """Admin: the item has been sent. Body: ``method`` (``hcb`` or ``physical``) and
        ``physical_from`` (``hq`` or ``local``, for physical). The fulfiller is the
        signed-in admin, who may not fulfil their own order."""
        body = OrderFulfillSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            method = services.fulfillment_method(
                body.validated_data["method"], body.validated_data["physical_from"]
            )
            order = services.fulfill_order(
                self.get_object(),
                actor=request.user,
                method=method,
                request=request,
            )
        except ShopError as exc:
            return _error(exc)
        return Response(OrderSerializer(order).data)

    @action(detail=True, methods=["post"])
    def refund(self, request, pk=None):
        """Admin: send the currency and the stock back."""
        try:
            order = services.refund_order(self.get_object(), actor=request.user, request=request)
        except ShopError as exc:
            return _error(exc)
        return Response(OrderSerializer(order).data)
