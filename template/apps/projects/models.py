"""Projects, their ship state machine and the project check's stored verdict."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone
from django_fsm import ConcurrentTransitionMixin, FSMField, transition

from apps.projects.checks import CheckStatus

CHECK_CHOICES = [(status.value, status.value.capitalize()) for status in CheckStatus]


class ProjectState(models.TextChoices):
    DRAFT = "draft", "Draft"
    IN_REVIEW = "in_review", "In review"
    NEEDS_CHECKPOINT = "needs_checkpoint", "Needs checkpoint"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class Project(ConcurrentTransitionMixin, models.Model):
    """A teen's project. ``state`` only ever changes through the transitions below."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="projects",
    )
    # Answers to the program's own ship questions (ship_fields in ysws.json).
    extra = models.JSONField(default=dict, blank=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    repo_url = models.URLField(max_length=500, blank=True, default="")
    demo_url = models.URLField(
        max_length=500,
        blank=True,
        default="",
        help_text="A live demo or video; Ari requires one for software projects.",
    )
    cover = models.FileField(
        upload_to="projects/covers/",
        blank=True,
        default="",
        help_text="Optional cover picture (PNG, JPEG, GIF or WebP). Validated by content.",
    )

    state = FSMField(
        max_length=32,
        choices=ProjectState.choices,
        default=ProjectState.DRAFT,
        db_index=True,
        protected=True,
    )

    # Outcome of the last project check (apps/projects/checks.py).
    check_status = models.CharField(
        max_length=16,
        choices=CHECK_CHOICES,
        default=CheckStatus.INCONCLUSIVE.value,
    )
    check_reasons = models.JSONField(default=list, blank=True)
    language_ratio = models.FloatField(null=True, blank=True)
    total_seconds = models.IntegerField(null=True, blank=True)
    source_files = models.IntegerField(null=True, blank=True)
    total_files = models.IntegerField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    reviewer_notes = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["user", "state"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.user_id})"

    # -- state machine -------------------------------------------------------
    @transition(
        field=state,
        source=[ProjectState.DRAFT, ProjectState.NEEDS_CHECKPOINT, ProjectState.REJECTED],
        target=ProjectState.IN_REVIEW,
    )
    def mark_submitted(self) -> None:
        """The project is with the reviewers (Ari)."""

    @transition(
        field=state,
        source=[ProjectState.DRAFT, ProjectState.IN_REVIEW, ProjectState.REJECTED],
        target=ProjectState.NEEDS_CHECKPOINT,
    )
    def request_changes(self) -> None:
        """The project is not ready to be reviewed yet."""

    @transition(field=state, source=ProjectState.IN_REVIEW, target=ProjectState.APPROVED)
    def approve(self) -> None:
        """A reviewer approved the ship."""

    @transition(field=state, source=ProjectState.IN_REVIEW, target=ProjectState.REJECTED)
    def reject(self) -> None:
        """A reviewer rejected the ship."""


class HackatimeLink(models.Model):
    """One Hackatime project counted towards one program project.

    A program project may link several Hackatime projects, but a Hackatime
    project belongs to at most one program project, so the same hours can
    never be shipped twice. ``user`` repeats ``project.user`` so the database
    can enforce that (Hackatime project names are only unique per person).
    """

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="hackatime_links")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="hackatime_project_linked_once"),
        ]

    def __str__(self) -> str:
        return f"{self.name} -> project {self.project_id}"

    def save(self, *args, **kwargs):
        self.user_id = self.project.user_id
        return super().save(*args, **kwargs)
