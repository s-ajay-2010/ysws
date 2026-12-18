"""User-facing site routes, mounted at the root."""

from __future__ import annotations

from django.urls import path
from django.views.generic import RedirectView

from apps.web import panel_views, views

app_name = "web"

urlpatterns = [
    # "/" is always the public sign-in page; signed-in users live at /home.
    path("", views.index, name="index"),
    path("home", views.home, name="home"),
    path("home/", RedirectView.as_view(pattern_name="web:home", query_string=True)),
    # The RSVP page. /rsvp is canonical;
    # /rsvp/ and the old /landing/ redirect to it.
    path("rsvp", views.rsvp, name="rsvp"),
    path("rsvp/", RedirectView.as_view(pattern_name="web:rsvp", query_string=True)),
    path("landing/", RedirectView.as_view(pattern_name="web:rsvp", query_string=True)),
    path("shop/", views.shop, name="shop"),
    path("orders/", views.orders, name="orders"),
    path("settings/", views.account_settings, name="settings"),
    # Site docs: /docs is canonical, /docs/ lands there too.
    path("docs", views.docs, name="docs"),
    path("docs/", RedirectView.as_view(pattern_name="web:docs", query_string=True)),
    path("projects/<int:project_id>/ship/", views.ship_project, name="ship_project"),
    path("logout/", views.logout_view, name="logout"),
    # The admin panel. /admin is canonical; /admin/ lands there too. Django's
    # own admin moved to /django-admin/ (see config/urls.py).
    path("admin", panel_views.panel_home, name="panel"),
    path("admin/", RedirectView.as_view(pattern_name="web:panel", query_string=True)),
    path("admin/orders/", panel_views.panel_orders, name="panel_orders"),
    path("admin/shop/", panel_views.panel_shop, name="panel_shop"),
    path("admin/users/", panel_views.panel_users, name="panel_users"),
    # Old /panel/ links keep working.
    path("panel/", RedirectView.as_view(pattern_name="web:panel", query_string=True)),
    path(
        "panel/<str:section>/",
        RedirectView.as_view(url="/admin/%(section)s/", query_string=True),
    ),
]
