"""Organizer setup API.

* ``GET  /api/v1/setup/status`` - public: may this browser open the console?
* ``POST /api/v1/setup/unlock`` - first run only: trade a setup code for access.
* ``GET  /api/v1/setup`` - every field, its value and where it comes from,
  the URLs to paste into other services, and the launch checklist.
* ``PATCH /api/v1/setup`` - ``{"values": {key: value | null}, "shop_open": bool}``.
* ``GET  /api/v1/setup/env`` - the effective config as a ``.env`` file.
* ``/api/v1/setup/shop-items[/<id>]`` - add, edit and remove shop items.

Admins can always use the console. Before any admin exists, a browser that
entered a setup code may use it, and the first person to sign in from that
browser becomes the admin.
"""

from __future__ import annotations

import time

from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import SAFE_METHODS, AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import SHOP_ITEM_DELETED, SHOP_ITEM_SAVED, record_audit
from apps.common.ratelimit import ScopedRateThrottle
from apps.program import services
from apps.program.conf import live
from apps.shop.models import ShopItem
from apps.shop.pricing import hours_for_price
from apps.shop.serializers import ShopItemSerializer
from apps.web.panel_forms import ShopItemForm


class CanSetup(BasePermission):
    message = "Only organizers can change the program setup."

    def has_permission(self, request, view) -> bool:
        if not services.can_edit(request):
            return False
        if request.method not in SAFE_METHODS and not request.user.is_authenticated:
            # DRF checks CSRF only for signed-in sessions. A setup-code unlock
            # is session-only too, so its writes need the same check, or any
            # same-site page could post forms into this console.
            SessionAuthentication().enforce_csrf(request)
        return True


class _UnlockThrottle(ScopedRateThrottle):
    scope = "setup_unlock"


class _WriteThrottle(ScopedRateThrottle):
    scope = "setup_write"


def _actor(request):
    return request.user if request.user.is_authenticated else None


@api_view(["GET"])
@permission_classes([AllowAny])
def status_view(request):
    admin_exists = services.admin_exists()
    return Response(
        {
            "can_edit": services.can_edit(request),
            "admin_exists": admin_exists,
            "unlocked": services.session_unlocked(request) and not admin_exists,
            "signed_in": request.user.is_authenticated,
            "signin_ready": bool(
                live.HACKCLUB_CLIENT_ID
                and live.HACKCLUB_CLIENT_SECRET
                and live.HACKCLUB_REDIRECT_URI
            ),
        }
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([_UnlockThrottle])
def unlock_view(request):
    if services.admin_exists():
        return Response(
            {
                "detail": "This program already has an admin. Sign in as them to open setup.",
                "code": "admin_exists",
            },
            status=status.HTTP_409_CONFLICT,
        )
    if not services.check_setup_code(str(request.data.get("code", ""))):
        return Response(
            {"detail": "That setup code isn't right.", "code": "bad_code"},
            status=status.HTTP_403_FORBIDDEN,
        )
    request.session.cycle_key()
    request.session[services.SETUP_SESSION_KEY] = time.time()
    return Response({"unlocked": True})


class SetupView(APIView):
    permission_classes = [CanSetup]

    def get_throttles(self):
        return [_WriteThrottle()] if self.request.method == "PATCH" else []

    def get(self, request):
        return Response(services.describe(request))

    def patch(self, request):
        values = request.data.get("values") or {}
        if not isinstance(values, dict):
            return Response(
                {"detail": "values must be an object.", "code": "invalid"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        shop_open = request.data.get("shop_open")
        if shop_open is not None and not isinstance(shop_open, bool):
            return Response(
                {"detail": "shop_open must be true or false.", "code": "invalid"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            services.apply_changes(values, user=_actor(request))
        except services.SetupInvalid as exc:
            return Response(
                {"detail": "Some values need fixing.", "code": "invalid", "errors": exc.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if shop_open is not None:
            services.set_shop_open(shop_open)
        return Response(services.describe(request))


@api_view(["GET"])
@permission_classes([CanSetup])
def env_view(request):
    response = HttpResponse(services.env_export(), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{live.PROGRAM.slug}.env"'
    response["Cache-Control"] = "no-store"
    return response


def _item_json(item: ShopItem, request) -> dict:
    data = ShopItemSerializer(item, context={"request": request}).data
    data["order_count"] = getattr(item, "order_count", None)
    if data["order_count"] is None:
        data["order_count"] = item.orders.count()
    return data


def _form_errors(form) -> Response:
    return Response(
        {
            "detail": "Some values need fixing.",
            "code": "invalid",
            "errors": {k: " ".join(v) for k, v in form.errors.items()},
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _save_item(request, item: ShopItem | None) -> Response:
    data = request.data.copy() if hasattr(request.data, "copy") else dict(request.data)
    if item is not None:
        # Partial edit: anything not sent keeps its value.
        for name in ("name", "description", "price", "stock", "is_active"):
            if name not in data:
                data[name] = getattr(item, name)
    if "is_active" in data and isinstance(data["is_active"], str):
        data["is_active"] = data["is_active"].lower() in ("1", "true", "on", "yes")
    form = ShopItemForm(data, request.FILES, instance=item)
    if not form.is_valid():
        return _form_errors(form)
    created = item is None
    changed = list(form.changed_data)
    with transaction.atomic():
        if item is not None and "stock" not in changed:
            form.instance.stock = ShopItem.objects.select_for_update().get(pk=item.pk).stock
        saved = form.save(commit=False)
        saved.hours_equivalent = hours_for_price(saved.price)
        saved.save()
        record_audit(
            SHOP_ITEM_SAVED,
            actor=_actor(request),
            request=request,
            target=saved,
            metadata={"created": created, "changed": changed, "via": "setup"},
        )
    return Response(
        _item_json(saved, request),
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


class ShopItemsView(APIView):
    permission_classes = [CanSetup]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_throttles(self):
        return [_WriteThrottle()] if self.request.method == "POST" else []

    def get(self, request):
        items = ShopItem.objects.annotate(order_count=Count("orders")).order_by(
            "-is_active", "price", "id"
        )
        return Response([_item_json(i, request) for i in items])

    def post(self, request):
        return _save_item(request, None)


class ShopItemDetailView(APIView):
    permission_classes = [CanSetup]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    throttle_classes = [_WriteThrottle]

    def patch(self, request, pk: int):
        return _save_item(request, get_object_or_404(ShopItem, pk=pk))

    def delete(self, request, pk: int):
        item = get_object_or_404(ShopItem, pk=pk)
        if item.orders.exists():
            return Response(
                {
                    "detail": f"{item.name} has orders, so it can't be deleted. Hide it instead.",
                    "code": "has_orders",
                },
                status=status.HTTP_409_CONFLICT,
            )
        with transaction.atomic():
            record_audit(
                SHOP_ITEM_DELETED,
                actor=_actor(request),
                request=request,
                target=item,
                metadata={"name": item.name, "price": item.price, "via": "setup"},
            )
            image = item.image
            item.delete()
        if image:
            transaction.on_commit(lambda: image.storage.delete(image.name))
        return Response(status=status.HTTP_204_NO_CONTENT)
