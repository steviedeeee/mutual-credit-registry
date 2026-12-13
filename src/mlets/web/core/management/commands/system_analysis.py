"""Check the community's books.

    python manage.py system_analysis
    python manage.py system_analysis --community your-town

The ledger guarantees that every payment is balanced and that the community
nets to zero. This command proves it on the live database and is the first
thing to run when a period refuses to close. It exits non-zero if anything is
wrong, so a cron job or a wrapper can alert on it.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from mlets.web.core.community import current_community
from mlets.web.core.db import query_all, query_one


def _amount(minor: int) -> str:
    sign = "-" if minor < 0 else ""
    digits = str(abs(int(minor))).rjust(3, "0")
    return f"{sign}{digits[:-2]}.{digits[-2:]}"


class Command(BaseCommand):
    help = "Verify that every payment balances and the community nets to zero."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )
        community_id = str(community["id"])

        check = query_one(
            "SELECT net_minor, payments FROM community_balance_check WHERE community_id = %s",
            [community_id],
        ) or {"net_minor": 0, "payments": 0}
        balances = query_all(
            """
            SELECT
              COALESCE(SUM(CASE WHEN balance_minor > 0 THEN balance_minor ELSE 0 END), 0)::bigint
                AS positive,
              COALESCE(SUM(CASE WHEN balance_minor < 0 THEN -balance_minor ELSE 0 END), 0)::bigint
                AS negative,
              COUNT(*) FILTER (WHERE balance_minor > 0)::integer AS in_credit,
              COUNT(*) FILTER (WHERE balance_minor < 0)::integer AS in_debt
              FROM account_balance
             WHERE community_id = %s AND kind = 'member'
            """,
            [community_id],
        )[0]
        unbalanced = query_all(
            """
            SELECT p.id, SUM(l.amount_minor)::bigint AS net
              FROM payment p
              JOIN payment_line l ON l.payment_id = p.id
             WHERE p.community_id = %s
             GROUP BY p.id
            HAVING SUM(l.amount_minor) <> 0
             ORDER BY p.id
            """,
            [community_id],
        )

        self.stdout.write(f"Community: {community['name']} ({community['slug']})")
        self.stdout.write(f"Payments: {check['payments']}")
        self.stdout.write(
            f"Members in credit: {balances['in_credit']} "
            f"({_amount(balances['positive'])})"
        )
        self.stdout.write(
            f"Members in debt:   {balances['in_debt']} "
            f"({_amount(balances['negative'])})"
        )

        if unbalanced:
            self.stdout.write("")
            self.stderr.write(
                self.style.ERROR(
                    f"{len(unbalanced)} payment(s) do not balance. Their IDs:"
                )
            )
            for row in unbalanced:
                self.stderr.write(f"  {row['id']}  net {_amount(row['net'])}")
            raise CommandError(
                "The books do not net to zero. Do not close the period."
            )

        if check["net_minor"] != 0:
            self.stderr.write(
                self.style.ERROR(
                    f"System analysis reads {_amount(check['net_minor'])}, not zero."
                )
            )
            raise CommandError(
                "The books do not net to zero. Do not close the period."
            )

        self.stdout.write(self.style.SUCCESS("System analysis: 0.00 — the books balance."))

    def _community(self, slug):
        if slug:
            return query_one(
                "SELECT id, slug, name FROM community WHERE slug = %s", [slug]
            )
        return current_community()
