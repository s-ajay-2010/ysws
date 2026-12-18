from __future__ import annotations

from rest_framework import serializers

from apps.shop.models import Order, ShopItem
from apps.shop.services import MAX_QUANTITY


class ShopItemSerializer(serializers.ModelSerializer):
    """A shop item. Everything here is server-owned; admins edit it in the admin."""

    class Meta:
        model = ShopItem
        fields = [
            "id",
            "name",
            "description",
            "price",
            "hours_equivalent",
            "stock",
            "image",
            "is_active",
            "created_at",
        ]
        read_only_fields = fields


class OrderCreateSerializer(serializers.Serializer):
    """What a buyer may send to place an order."""

    item_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY, default=1)


class OrderFulfillSerializer(serializers.Serializer):
    """How an admin fulfils an order: HCB, or physical from HQ or locally.

    There is no name field: the fulfiller is always the signed-in admin."""

    method = serializers.ChoiceField(choices=["hcb", "physical"])
    physical_from = serializers.ChoiceField(
        choices=["hq", "local"], required=False, allow_blank=True, default=""
    )


class OrderSerializer(serializers.ModelSerializer):
    """An order: what was bought, what it cost and where it stands."""

    user = serializers.IntegerField(source="user_id", read_only=True)
    item = ShopItemSerializer(read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "user",
            "item",
            "quantity",
            "unit_price",
            "total_amount",
            "state",
            "refunded_amount",
            "placed_at",
            "created_at",
            "updated_at",
            "fulfilled_at",
            "fulfillment_method",
            "fulfilled_by_name",
            "cancelled_at",
            "closed_at",
        ]
        read_only_fields = fields
