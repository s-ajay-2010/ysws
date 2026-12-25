"""Root URL configuration."""

from __future__ import annotations

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.reviewing import views as reviewing_views
from apps.web import api as spa_api


def built_with_view(request):
    from django.conf import settings
    from django.http import Http404, JsonResponse

    if not settings.BUILT_WITH:
        raise Http404
    return JsonResponse(settings.BUILT_WITH)


urlpatterns = [
    path("", include("apps.web.urls")),
    # The React app (frontend/) and the two endpoints only it needs.
    path("app", spa_api.spa),
    path("app/", spa_api.spa),
    path("app/<path:path>", spa_api.spa),
    path("api/v1/session", spa_api.session, name="session"),
    path("api/v1/hackatime/projects", spa_api.hackatime_projects, name="hackatime-projects"),
    path("django-admin/", admin.site.urls),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/hackatime/", include("apps.hackatime.urls")),
    path("api/v1/", include("apps.accounts.api_urls")),
    path("api/v1/", include("apps.hackatime.api_urls")),
    path("api/v1/", include("apps.projects.urls")),
    path("api/v1/", include("apps.reviews.urls")),
    path("api/v1/", include("apps.ledger.urls")),
    path("api/v1/", include("apps.shop.urls")),
    path("api/v1/", include("apps.common.urls")),
    path("api/v1/", include("apps.program.urls")),
    path("api/v1/", include("apps.reviewing.urls")),
    # The built-in reviewer panel (own review pipeline only).
    path("review", reviewing_views.panel_view, name="review-panel"),
    # Lightweight liveness probe for the platform / load balancer.
    path("healthz", lambda request: HttpResponse("ok", content_type="text/plain")),
    path(".well-known/ysws-builder.json", built_with_view),
    path("api/v1/schema", SpectacularAPIView.as_view(), name="schema"),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema-slash"),
    # Interactive API reference. The site's own docs live at /docs (apps.web).
    path("api/v1/docs", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
    path("api/v1/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs-slash"),
]

# Slack endpoints only when the program uses Slack (ysws.json "modules").
if settings.YSWS.modules.slack:
    urlpatterns.append(path("api/v1/", include("apps.integrations.urls")))

# Uploaded files (shop item pictures). In production they come from S3, or from
# whatever serves MEDIA_ROOT; Django only serves them itself while DEBUG is on.
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
