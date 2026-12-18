"""Append-only audit log.

Every privileged or security-relevant action (sign-in, sign-out, role change,
ban, flag flip, later: ledger and review decisions) writes one row here.

The log is append-only in three layers:

1. ``AuditEventQuerySet.update()``/``delete()`` raise;
2. ``AuditEvent.save()``/``delete()`` raise on an existing row;
3. PostgreSQL installs a trigger that rejects ``UPDATE``/``DELETE`` outright, so
   even a raw ``psql`` session or a future bug cannot rewrite history.

Rows are never hard-deleted either: retention, if ever needed, archives rows.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class ImmutableAuditEvent(RuntimeError):
    """Raised when code tries to modify or delete an audit row."""


class AuditEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableAuditEvent("audit events are append-only: update() is blocked")

    def delete(self):
        raise ImmutableAuditEvent("audit events are append-only: delete() is blocked")


class AuditEvent(models.Model):
    """One immutable fact: who did what, to which object, under which request."""

    class Source(models.TextChoices):
        WEB = "web", "Web request"
        WORKER = "worker", "Background worker"
        ADMIN = "admin", "Django admin"
        SYSTEM = "system", "System / migration"

    action = models.CharField(max_length=64, db_index=True)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.WEB)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_events",
        help_text="The signed-in user who caused the event, when there is one.",
    )
    actor_role = models.CharField(
        max_length=16,
        blank=True,
        default="",
        help_text="Snapshot of the actor's role at the time of the event.",
    )
    target_type = models.CharField(max_length=64, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    request_id = models.CharField(max_length=64, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=256, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        ordering = ("-id",)
        verbose_name = "audit event"
        verbose_name_plural = "audit events"
        indexes = [
            models.Index(fields=["target_type", "target_id"]),
            models.Index(fields=["action", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M:%S} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableAuditEvent("audit events are append-only: cannot be modified")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableAuditEvent("audit events are append-only: cannot be deleted")
