"""Accounts: the user model, roles and account state.

Identity is the Hack Club Auth OIDC ``sub`` claim (``hca_id``). There is no
local password: the only way in is the OAuth callback, so ``hca_id`` is the
username field and passwords are unusable.
"""

from __future__ import annotations

from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class UserRole(models.TextChoices):
    USER = "user", "User"
    ADMIN = "admin", "Admin"


class UserManager(BaseUserManager):
    """Creates users keyed by their Hack Club Auth subject."""

    use_in_migrations = True

    def create_user(
        self,
        hca_id: str,
        *,
        email: str | None = None,
        display_name: str = "",
        role: str = UserRole.USER,
        **extra,
    ) -> User:
        if not hca_id or not hca_id.strip():
            raise ValueError("hca_id (the Hack Club Auth subject) is required")
        user = self.model(
            hca_id=hca_id.strip(),
            email=self.normalize_email(email) if email else None,
            display_name=display_name or "",
            role=role,
            **extra,
        )
        # No local login: the password column stays unusable.
        user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, hca_id: str, **extra) -> User:
        extra.setdefault("role", UserRole.ADMIN)
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra["is_staff"] is not True or extra["is_superuser"] is not True:
            raise ValueError("Superuser must have is_staff=True and is_superuser=True.")
        return self.create_user(hca_id, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """A participant or admin, identified by their HCA subject.

    Reviewing is a flag (``is_reviewer``), not a role: any user can be trusted
    to review ships without gaining admin powers.
    """

    hca_id = models.CharField(
        max_length=191,
        unique=True,
        help_text="Hack Club Auth OIDC subject (the 'sub' claim). Never changes.",
    )
    email = models.EmailField(null=True, blank=True, unique=True)
    display_name = models.CharField(max_length=150, blank=True, default="")
    slack_id = models.CharField(max_length=64, null=True, blank=True, unique=True)

    # Shipping address, synced from the Hack Club Auth ``address`` scope. Kept
    # as separate parts so a label can be printed. Admins may correct it in the
    # panel, but the next sign-in that carries an address overwrites it.
    address_street = models.CharField(max_length=255, blank=True, default="")
    address_city = models.CharField(max_length=100, blank=True, default="")
    address_region = models.CharField(max_length=100, blank=True, default="")
    address_postal_code = models.CharField(max_length=20, blank=True, default="")
    address_country = models.CharField(max_length=64, blank=True, default="")

    role = models.CharField(max_length=16, choices=UserRole.choices, default=UserRole.USER)
    is_reviewer = models.BooleanField(
        default=False,
        help_text="May review ships. Independent of role; admins can always review.",
    )
    verification_status = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Raw verification status from Hack Club Auth at last login.",
    )
    is_eligible = models.BooleanField(
        default=False,
        help_text="Whether the participant may ship projects (from HCA verification).",
    )

    is_banned = models.BooleanField(default=False)
    banned_reason = models.CharField(max_length=300, blank=True, default="")

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(
        default=False, help_text="Access to the Django admin (not the review queue)."
    )
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "hca_id"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=[choice.value for choice in UserRole]),
                name="accounts_user_role_valid",
            ),
        ]
        indexes = [models.Index(fields=["role"]), models.Index(fields=["is_banned"])]

    def __str__(self) -> str:
        return self.display_name or self.email or f"user {self.pk}"

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower() or None
        return super().save(*args, **kwargs)

    @property
    def avatar_url(self) -> str:
        """The Slack profile picture via Cachet, or "" (no Slack ID, or Cachet off)."""
        base = getattr(settings, "CACHET_BASE_URL", "")
        if not base or not self.slack_id:
            return ""
        return f"{base}/users/{quote(self.slack_id, safe='')}/r"

    @property
    def address(self) -> str:
        """One-line postal address for the admin, or "" when unknown."""
        parts = (
            self.address_street,
            self.address_city,
            self.address_region,
            self.address_postal_code,
            self.address_country,
        )
        return ", ".join(part for part in parts if part)

    # -- derived permissions -------------------------------------------------
    @property
    def can_review(self) -> bool:
        """Flagged reviewers, admins and superusers can review ships."""
        return self.is_reviewer or self.is_admin_role

    @property
    def is_admin_role(self) -> bool:
        """Admins manage roles, bans and later payouts."""
        return self.is_superuser or self.role == UserRole.ADMIN

    @property
    def can_access(self) -> bool:
        """An account may be used: enabled and not banned."""
        return self.is_active and not self.is_banned
