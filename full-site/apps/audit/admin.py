"""Read-only Django admin for the audit log."""

from __future__ import annotations

from django.contrib import admin

from apps.audit.models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "actor", "source", "target_type", "target_id")
    list_filter = ("action", "source", "actor_role")
    search_fields = ("action", "target_type", "target_id", "request_id", "actor__display_name")
    date_hierarchy = "created_at"
    ordering = ("-id",)
    readonly_fields = (
        "action",
        "source",
        "actor",
        "actor_role",
        "target_type",
        "target_id",
        "request_id",
        "ip_address",
        "user_agent",
        "metadata",
        "created_at",
    )

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
