"""The program's own review pipeline (``reviews.mode = "own"`` in ysws.json).

Each time a project ships it gets one *round*: a pass per stage, in the order
the program chose (fraud check, first pass, second pass). Passes open one at a
time; a reviewer claims one, decides it, and the next opens. Every review
stage of a round (first pass, second pass, custom reviews) is done by a
different person, and nobody reviews their own project.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class Stage(models.TextChoices):
    FRAUD = "fraud", "Fraud check"
    FIRST_PASS = "first_pass", "First pass"
    SECOND_PASS = "second_pass", "Second pass"


class PassStatus(models.TextChoices):
    WAITING = "waiting", "Waiting for an earlier stage"
    OPEN = "open", "Open"
    CLAIMED = "claimed", "Claimed"
    DONE = "done", "Done"
    SKIPPED = "skipped", "Skipped"


class Decision(models.TextChoices):
    APPROVE = "approve", "Approve / clear"
    CHANGES = "changes", "Request changes"
    REJECT = "reject", "Reject"


class ReviewPass(models.Model):
    project = models.ForeignKey(
        "projects.Project", on_delete=models.CASCADE, related_name="review_passes"
    )
    round = models.PositiveIntegerField(help_text="The ship attempt (the review's version).")
    # A built-in Stage or a stage the program defined in ysws.json.
    stage = models.CharField(max_length=32)
    position = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=16, choices=PassStatus.choices, default=PassStatus.WAITING, db_index=True
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="review_passes",
    )
    claimed_at = models.DateTimeField(null=True, blank=True)
    decision = models.CharField(max_length=16, choices=Decision.choices, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    approved_seconds = models.PositiveIntegerField(null=True, blank=True)
    quality = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("project_id", "round", "position")
        constraints = [
            models.UniqueConstraint(
                fields=["project", "round", "stage"], name="review_pass_one_per_stage"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_stage_display()} of project {self.project_id} (round {self.round})"

    def get_stage_display(self) -> str:
        spec = settings.YSWS.reviews.stage(self.stage)
        return spec.label if spec else self.stage.replace("_", " ").capitalize()

    @property
    def kind(self) -> str:
        spec = settings.YSWS.reviews.stage(self.stage)
        return spec.kind if spec else "review"


class ReviewDraft(models.Model):
    """A reviewer's unsaved decision on a pass, kept on the server so it follows
    them to another device. Gone once they decide, or after
    ``reviews.draft_minutes``."""

    review_pass = models.ForeignKey(ReviewPass, on_delete=models.CASCADE, related_name="drafts")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="review_drafts"
    )
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["review_pass", "reviewer"], name="review_draft_one_per_reviewer"
            ),
        ]

    def __str__(self) -> str:
        return f"draft of pass {self.review_pass_id} by {self.reviewer_id}"
