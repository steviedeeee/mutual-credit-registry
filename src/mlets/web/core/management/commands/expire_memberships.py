"""Expire memberships whose calendar year has ended.

    python manage.py expire_memberships
    python manage.py expire_memberships --apply

The membership year ends on 31 December. Expiry is administrator-confirmed,
not automatic: the national-currency joining fee is outside this program, so a
member is not blocked from trading merely because that fee is unpaid. Run the
command without ``--apply`` first to see who would expire, then with
``--apply`` to record it.

The program does not calculate or collect the joining fee.
"""

from __future__ import annotations

from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from mlets.web.core.audit import record_event
from mlets.web.core.community import current_community


class Command(BaseCommand):
    help = "Mark memberships expired after 31 December (dry run unless --apply)."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the expiry. Without it, only list who would expire.",
        )
        parser.add_argument(
            "--on",
            default=None,
            help="Treat this date as today (YYYY-MM-DD), for testing.",
        )

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )
        today = date.fromisoformat(options["on"]) if options["on"] else date.today()

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT ms.id, ms.member_number, m.first_name, m.last_name,
                       ms.expires_on
                  FROM membership ms
                  JOIN member m ON m.id = ms.member_id
                 WHERE ms.community_id = %s
                   AND ms.status = 'active'
                   AND ms.expires_on IS NOT NULL
                   AND ms.expires_on < %s
                 ORDER BY ms.member_number
                """,
                [community["id"], today],
            )
            rows = cursor.fetchall()

        if not rows:
            self.stdout.write("No memberships have expired.")
            return

        for row in rows:
            membership_id, number, first, last, expires_on = row
            name = " ".join(p for p in (first, last) if p).strip()
            self.stdout.write(
                f"  {number}  {name or '—'}  expired {expires_on.isoformat()}"
            )

        if not options["apply"]:
            self.stdout.write(
                self.style.WARNING(
                    f"{len(rows)} membership(s) would expire. "
                    "Run again with --apply to record it."
                )
            )
            return

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE membership
                   SET status = 'expired', updated_at = now()
                 WHERE community_id = %s
                   AND status = 'active'
                   AND expires_on IS NOT NULL
                   AND expires_on < %s
                """,
                [community["id"], today],
            )
            changed = cursor.rowcount

        for membership_id, _number, *_ in rows:
            record_event(
                community_id=community["id"],
                actor="expire_memberships",
                action="membership.expired",
                object_type="membership",
                object_id=membership_id,
                before={"status": "active"},
                after={"status": "expired", "reason": "calendar year ended"},
            )

        self.stdout.write(self.style.SUCCESS(f"{changed} membership(s) marked expired."))

    def _community(self, slug):
        if slug:
            from mlets.web.core.db import query_one

            return query_one(
                "SELECT id, slug, name FROM community WHERE slug = %s", [slug]
            )
        return current_community()
