"""Review records: what was sent to Ari and what came back."""

from __future__ import annotations

from django.db import models
from django.utils import timezone


class ReviewStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    CHANGES = "changes", "Changes requested"
    REJECTED = "rejected", "Rejected"


class Review(models.Model):
    """The current submission of one project to Ari.

    Resubmitting the same project bumps ``version`` and reuses this row: Ari
    identifies a project by our ``external_id``, so there is one live review per
    project rather than a separate audit of every attempt.
    """

    project = models.OneToOneField(
        "projects.Project", on_delete=models.CASCADE, related_name="review"
    )
    ari_id = models.CharField(
        max_length=64, blank=True, default="", help_text="Ari's id for the submission."
    )
    status = models.CharField(
        max_length=16, choices=ReviewStatus.choices, default=ReviewStatus.PENDING
    )
    version = models.PositiveIntegerField(default=1)
    approved_seconds = models.PositiveIntegerField(
        null=True, blank=True, help_text="Time Ari approved, as reported by its decision."
    )
    last_event = models.CharField(max_length=64, blank=True, default="")
    # Automatic fraud flags raised when this round was submitted (own reviews).
    flags = models.JSONField(default=list, blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    # When this project was last rejected. Unlike decided_at, a resubmission
    # never clears it, so the streak bonus can't forget a rejection.
    last_rejected_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-submitted_at",)

    def __str__(self) -> str:
        return f"review {self.ari_id or self.project_id} ({self.status})"


class AriDelivery(models.Model):
    """One webhook delivery. The unique id is what makes replays harmless."""

    delivery_id = models.CharField(max_length=128, unique=True)
    event = models.CharField(max_length=64, blank=True, default="")
    external_id = models.CharField(max_length=64, blank=True, default="")
    received_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("-received_at",)

    def __str__(self) -> str:
        return self.delivery_id
