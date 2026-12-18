"""Admin for the shop.

Stock and prices are edited here. Orders are read-only in the admin: money
moves through the API's cancel/refund actions, which write the audit trail.
"""

from __future__ import annotations

from django import forms
from django.contrib import admin

from apps.common.images import check_image_upload
from apps.shop.models import Order, ShopItem
from apps.shop.pricing import hours_for_price


class ShopItemAdminForm(forms.ModelForm):
    """Same picture check as the panel: uploads are served from our own origin,
    so only real PNG, JPEG, GIF or WebP files may be stored."""

    class Meta:
        model = ShopItem
        fields = (
            "name",
            "description",
            "price",
            "stock",
            "image",
            "is_active",
            "created_at",
        )

    def clean_image(self):
        image = self.cleaned_data.get("image")
        # Unchanged (existing file or nothing) or cleared: nothing to check.
        if not image or not hasattr(image, "content_type"):
            return image
        return check_image_upload(image, stem="item")


@admin.register(ShopItem)
class ShopItemAdmin(admin.ModelAdmin):
    form = ShopItemAdminForm
    list_display = (
        "id",
        "name",
        "price",
        "hours_equivalent",
        "stock",
        "is_active",
        "updated_at",
    )
    list_display_links = ("id", "name")
    list_editable = ("price", "stock", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "description")
    ordering = ("price", "id")
    # Derived from the price, as in the panel, so the two can't drift apart.
    readonly_fields = ("hours_equivalent",)

    def save_model(self, request, obj, form, change):
        obj.hours_equivalent = hours_for_price(obj.price)
        super().save_model(request, obj, form, change)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "item",
        "quantity",
        "total_amount",
        "refunded_amount",
        "state",
        "fulfillment_method",
        "placed_at",
    )
    list_filter = ("state", "fulfillment_method", "item")
    search_fields = ("user__display_name", "user__email", "idempotency_key")
    readonly_fields = (
        "user",
        "item",
        "quantity",
        "unit_price",
        "total_amount",
        "state",
        "idempotency_key",
        "refunded_amount",
        "placed_at",
        "created_at",
        "updated_at",
        "fulfilled_at",
        "fulfillment_method",
        "fulfilled_by",
        "fulfilled_by_name",
        "cancelled_at",
        "closed_at",
    )
    ordering = ("-id",)

    def has_add_permission(self, request) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
