"""Django admin for linked Hackatime accounts: view, and release an identity."""

from __future__ import annotations

from django.contrib import admin, messages

from apps.hackatime import services
from apps.hackatime.models import HackatimeAccount


@admin.register(HackatimeAccount)
class HackatimeAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "hackatime_user_id", "github_username", "has_token", "updated_at")
    search_fields = ("hackatime_user_id", "github_username", "user__display_name", "user__email")
    fields = ("user", "hackatime_user_id", "github_username", "slack_id", "trust_level", "scopes")
    readonly_fields = fields
    actions = ("release_identity",)

    @admin.display(boolean=True)
    def has_token(self, obj) -> bool:
        return obj.has_token

    @admin.action(description="Release Hackatime identity (lets another account link it)")
    def release_identity(self, request, queryset):
        for account in queryset.select_related("user"):
            services.release_identity(account=account, actor=request.user, request=request)
        messages.success(request, "Released. Those accounts can link Hackatime again.")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
