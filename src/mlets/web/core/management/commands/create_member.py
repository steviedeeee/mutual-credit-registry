"""Create a member, their membership and ledger account.

    python manage.py create_member --community your-town --number A1 \
        --first Alice --last Anders --email alice@example.org

    # Optionally a login for the member app:
    python manage.py create_member ... --username alice --password a-long-password

The Django admin can edit a member afterwards, but it does not create the
ledger account, so use this command for onboarding.
"""

from __future__ import annotations

import psycopg
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError as DjangoIntegrityError

from mlets.web.core.community import current_community
from mlets.web.core.db import ledger_repo, query_one

ROLES = ["member", "recorder", "accountant", "trustee", "administrator"]


class Command(BaseCommand):
    help = "Create a member, their membership and ledger account, and optionally a login."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument("--number", required=True, help="Trading number, e.g. A1.")
        parser.add_argument("--first", default="")
        parser.add_argument("--last", default="")
        parser.add_argument("--email", default=None)
        parser.add_argument("--phone", default=None)
        parser.add_argument("--username", default=None, help="Optional login username.")
        parser.add_argument("--password", default=None, help="Password for that login.")
        parser.add_argument("--role", default="member", choices=ROLES)
        parser.add_argument(
            "--no-charges",
            action="store_true",
            help="A staff membership that does not pay the monthly charges.",
        )

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )
        if options["username"] and not options["password"]:
            raise CommandError("--username needs --password for the first sign-in.")
        if options["username"] and get_user_model().objects.filter(
            username=options["username"]
        ).exists():
            raise CommandError(f"username {options['username']!r} is already taken")

        name = " ".join(p for p in (options["first"], options["last"]) if p).strip()
        try:
            with ledger_repo() as repo:
                member = repo.create_member(
                    member_number=options["number"],
                    first_name=options["first"],
                    last_name=options["last"],
                    email=options["email"],
                    phone=options["phone"],
                )
                membership = repo.create_membership(
                    community_id=str(community["id"]),
                    member_id=str(member.id),
                    member_number=options["number"],
                    account_name=name or options["number"],
                    charges_apply=not options["no_charges"],
                    role=options["role"],
                )
        except psycopg.errors.UniqueViolation as exc:
            raise CommandError(
                f"member number {options['number']!r} is already in use"
            ) from exc

        login = ""
        if options["username"]:
            try:
                user = get_user_model().objects.create_user(
                    options["username"],
                    options["email"] or "",
                    options["password"],
                    member=member.id,
                    membership=membership.id,
                )
            except DjangoIntegrityError as exc:
                raise CommandError(
                    f"username {options['username']!r} is already taken"
                ) from exc
            user.role = options["role"]
            user.save()
            login = (
                f"\n  Login: {options['username']} ({options['role']})"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Member {options['number']} created ({membership.id}).\n"
                f"  Ledger account: {membership.account_id}{login}"
            )
        )

    def _community(self, slug):
        if slug:
            return query_one(
                "SELECT id, slug, name FROM community WHERE slug = %s", [slug]
            )
        return current_community()
