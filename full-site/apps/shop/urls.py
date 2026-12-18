"""Shop routes, mounted at /api/v1/."""

from __future__ import annotations

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.shop import views

router = DefaultRouter()
router.register(r"shop/items", views.ShopItemViewSet, basename="shop-item")
router.register(r"shop/orders", views.OrderViewSet, basename="shop-order")

urlpatterns = [
    path("", include(router.urls)),
]
