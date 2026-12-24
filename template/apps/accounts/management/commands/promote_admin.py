"""Make an existing account an admin: ``manage.py promote_admin you@example.com``.

The account must have signed in once (with Hack Club Auth). Accepts an email,
a Slack id or a Hack Club Auth id. An exact Hack Club Auth id always wins.
Email and Slack id are only as fresh as the account's last sign-in, so the
command shows the match and asks before promoting it (``--yes`` skips that).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from apps.audit.services import ACCOUNT_ROLE_CHANGED, record_audit
from apps.program.models import ProgramConfig


class Command(BaseCommand):
    help = "Give an existing account the admin role (and reviewer access)."

    def add_arguments(self, parser):
        parser.add_argument("who", help="Hack Club Auth id (preferred), email or Slack id")
        parser.add_argument("--yes", action="store_true", help="Don't ask to confirm the match")

    def handle(self, *args, who: str, yes: bool = False, **options):
        User = get_user_model()
        user = User.objects.filter(hca_id=who).first() if who else None
        if user is None:
            matches = list(User.objects.filter(Q(email__iexact=who) | Q(slack_id=who))[:2])
            if not matches:
                raise CommandError(f"No account matches {who!r}. Sign in once first.")
            if len(matches) > 1:
                raise CommandError(f"More than one account matches {who!r}; use the hca id.")
            user = matches[0]

        self.stdout.write(
            f"Matched: {user} (hca id {user.hca_id or '-'}, email {user.email or '-'}, "
            f"slack {user.slack_id or '-'})"
        )
        if not yes and user.hca_id != who:
            answer = input("Promote this account to admin? Type 'yes' to continue: ")
            if answer.strip().lower() != "yes":
                raise CommandError("Not promoted.")

        with transaction.atomic():
            old = user.role
            user.role = "admin"
            user.is_staff = True
            user.is_superuser = True
            user.save(update_fields=["role", "is_staff", "is_superuser"])
            # An admin now exists, so the first-run setup code has done its job.
            ProgramConfig.objects.exclude(setup_code_hash="").update(setup_code_hash="")
            record_audit(
                ACCOUNT_ROLE_CHANGED,
                target=user,
                metadata={"from": old, "to": "admin", "via": "promote_admin"},
                source="system",
            )
        self.stdout.write(self.style.SUCCESS(f"{user} is now an admin."))
