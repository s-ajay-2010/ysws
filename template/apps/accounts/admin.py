"""Admin for accounts.

Accounts are created by the OAuth callback, so adding is disabled. Role and ban
changes made here are audited like any other path (and self role changes are
refused, so an admin cannot lock themselves out).

There are no local passwords. Django's auth admin routes a ``<id>/password/``
view that would set one for any account; this admin does not route it, never
shows the password column, and creates pre-provisioned accounts with an
unusable password.
"""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.accounts.models import User
from apps.accounts.roles import TooFewReviewers, ensure_reviewers_left
from apps.audit.models import AuditEvent
from apps.audit.services import (
    ACCOUNT_BANNED,
    ACCOUNT_REVIEWER_CHANGED,
    ACCOUNT_ROLE_CHANGED,
    ACCOUNT_UNBANNED,
    record_audit,
)

_ACCESS_FIELDS = ("is_staff", "is_superuser", "groups", "user_permissions")


class UserAdminForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        if self.instance.pk:
            current = User.objects.get(pk=self.instance.pk)
            after = {
                k: data[k]
                for k in ("is_reviewer", "role", "is_superuser", "is_active")
                if k in data
            }
            try:
                with transaction.atomic():
                    ensure_reviewers_left(current, **after)
            except TooFewReviewers as exc:
                raise forms.ValidationError(str(exc)) from None
        return data

    class Meta:
        model = User
        fields = (
            "hca_id",
            "email",
            "display_name",
            "slack_id",
            "role",
            "is_reviewer",
            "verification_status",
            "is_eligible",
            "is_banned",
            "banned_reason",
            "is_active",
            "is_staff",
            "is_superuser",
            "groups",
            "user_permissions",
            "date_joined",
            "last_login",
        )


class UserAdminAddForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("hca_id", "email", "display_name", "role", "is_reviewer")


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserAdminForm
    add_form = UserAdminAddForm
    ordering = ("-id",)
    list_display = (
        "id",
        "display_name",
        "email",
        "role",
        "is_reviewer",
        "is_eligible",
        "is_banned",
        "address",
        "last_login",
    )
    list_filter = ("role", "is_reviewer", "is_banned", "is_eligible", "is_active")
    search_fields = ("display_name", "email", "hca_id", "slack_id")
    readonly_fields = (
        "hca_id",
        "last_login",
        "date_joined",
        "address_street",
        "address_city",
        "address_region",
        "address_postal_code",
        "address_country",
    )
    fieldsets = (
        (
            "Identity (from Hack Club Auth)",
            {"fields": ("hca_id", "email", "display_name", "slack_id")},
        ),
        (
            "Shipping address (from Hack Club Auth)",
            {
                "fields": (
                    "address_street",
                    "address_city",
                    "address_region",
                    "address_postal_code",
                    "address_country",
                )
            },
        ),
        (
            "Access",
            {
                "fields": (
                    "role",
                    "is_reviewer",
                    "is_eligible",
                    "verification_status",
                    "is_active",
                    "is_banned",
                    "banned_reason",
                )
            },
        ),
        ("Django admin", {"fields": ("is_staff", "is_superuser", "groups", "user_permissions")}),
        ("System", {"fields": ("date_joined", "last_login")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("hca_id", "email", "display_name", "role", "is_reviewer"),
                "description": (
                    "Accounts normally appear on first Hack Club Auth sign-in. "
                    "Create one here only to pre-provision a reviewer or admin."
                ),
            },
        ),
    )

    def get_urls(self):
        # Only the OAuth callback may authenticate anyone, so the auth admin's
        # set-password view (which writes a usable password) is not reachable.
        return admin.ModelAdmin.get_urls(self)

    def get_readonly_fields(self, request, obj=None):
        # The subject and timestamps are fixed once the account exists, but the
        # add form has to set the subject when pre-provisioning an account.
        if obj is None:
            return ()
        fields = self.readonly_fields
        # Django admin access is a superuser's to give, and never to oneself
        # (matching the panel), so a staff account granted ``change_user``
        # still cannot make itself a superuser.
        if not request.user.is_superuser or obj.pk == request.user.pk:
            fields = (*fields, *_ACCESS_FIELDS)
        return fields

    def has_add_permission(self, request) -> bool:
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None) -> bool:
        # Only a superuser can edit a superuser (matching the panel and API):
        # staff with ``change_user`` see a superuser's row read-only.
        if obj is not None and obj.is_superuser and not request.user.is_superuser:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None) -> bool:
        # Accounts are closed by banning, never deleted: history and ledger
        # entries must keep pointing at a real person.
        return False

    def save_model(self, request, obj, form, change):
        previous = User.objects.filter(pk=obj.pk).first() if change else None
        if previous and previous.is_superuser and not request.user.is_superuser:
            raise PermissionDenied("Only a superuser can edit a superuser.")
        if previous and previous.role != obj.role:
            if obj.pk == request.user.pk:
                raise PermissionDenied("You cannot change your own role.")
            obj.is_staff = obj.is_superuser or obj.role == "admin"

        if previous is None:
            # A pre-provisioned account signs in through Hack Club Auth only.
            obj.set_unusable_password()

        with transaction.atomic():
            if previous is not None:
                locked = User.objects.select_for_update().get(pk=obj.pk)
                ensure_reviewers_left(
                    locked,
                    is_reviewer=obj.is_reviewer,
                    role=obj.role,
                    is_superuser=obj.is_superuser,
                    is_active=obj.is_active,
                )
            super().save_model(request, obj, form, change)
            if previous is None:
                return
            if previous.role != obj.role:
                record_audit(
                    ACCOUNT_ROLE_CHANGED,
                    actor=request.user,
                    request=request,
                    target=obj,
                    metadata={"from": previous.role, "to": obj.role, "reason": "django admin"},
                    source=AuditEvent.Source.ADMIN,
                )
            if previous.is_reviewer != obj.is_reviewer:
                record_audit(
                    ACCOUNT_REVIEWER_CHANGED,
                    actor=request.user,
                    request=request,
                    target=obj,
                    metadata={
                        "from": previous.is_reviewer,
                        "to": obj.is_reviewer,
                        "reason": "django admin",
                    },
                    source=AuditEvent.Source.ADMIN,
                )
            if previous.is_banned != obj.is_banned:
                record_audit(
                    ACCOUNT_BANNED if obj.is_banned else ACCOUNT_UNBANNED,
                    actor=request.user,
                    request=request,
                    target=obj,
                    metadata={"reason": obj.banned_reason, "via": "django admin"},
                    source=AuditEvent.Source.ADMIN,
                )

        newly_banned = obj.is_banned and (previous is None or not previous.is_banned)
        newly_disabled = previous is not None and previous.is_active and not obj.is_active
        if newly_banned or newly_disabled:
            from apps.accounts.sessions import revoke_user_sessions

            removed = revoke_user_sessions(obj)
            what = "Banned" if newly_banned else "Disabled"
            messages.info(request, f"{what} {obj}; {removed} active session(s) ended.")
