"""Make an existing account an admin: ``manage.py promote_admin you@example.com``.

The account must have signed in once (with Hack Club Auth). Accepts an email,
a Slack id or a Hack Club Auth id.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from apps.audit.services import ACCOUNT_ROLE_CHANGED, record_audit


class Command(BaseCommand):
    help = "Give an existing account the admin role (and reviewer access)."

    def add_arguments(self, parser):
        parser.add_argument("who", help="Email, Slack id or Hack Club Auth id")

    def handle(self, *args, who: str, **options):
        User = get_user_model()
        matches = list(
            User.objects.filter(Q(email__iexact=who) | Q(slack_id=who) | Q(hca_id=who))[:2]
        )
        if not matches:
            raise CommandError(f"No account matches {who!r}. Sign in once first.")
        if len(matches) > 1:
            raise CommandError(f"More than one account matches {who!r}; use the hca id.")
        user = matches[0]
        old = user.role
        user.role = "admin"
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["role", "is_staff", "is_superuser"])
        record_audit(
            ACCOUNT_ROLE_CHANGED,
            target=user,
            metadata={"from": old, "to": "admin", "via": "promote_admin"},
            source="system",
        )
        self.stdout.write(self.style.SUCCESS(f"{user} is now an admin."))
