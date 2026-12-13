"""Close a period.

    python manage.py close_period --current-period
    python manage.py close_period --label "2026 Q2"

Closing writes the closing snapshot for every member — balance, turnover,
transaction count and the balance-to-turnover ratio — and checks that the
community still nets to zero. It refuses to close a community that does not.
"""

from __future__ import annotations

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from mlets.domain.errors import LedgerError, ValidationError
from mlets.infra.charge_run import ChargeRunService
from mlets.web.core.db import ledger_repo


class Command(BaseCommand):
    help = "Close a period, write the closing snapshots, and check the zero sum."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument("--label", default=None, help="Label of the period.")
        parser.add_argument(
            "--current-period",
            action="store_true",
            help="Close the period that covers today.",
        )
        parser.add_argument("--closed-by", default="scheduled")

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )

        try:
            with ledger_repo() as repo:
                period = self._find_period(repo, community["id"], options)
                result = ChargeRunService(repo).close_period(
                    community_id=str(community["id"]),
                    period_id=str(period.id),
                    closed_by=options["closed_by"],
                )
        except (LedgerError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Period closed. {len(result.balances)} member snapshot(s) written. "
                "The system analysis reads zero."
            )
        )

    def _community(self, slug):
        if slug:
            from mlets.web.core.db import query_one

            return query_one(
                "SELECT id, slug, name, unit_name, decimal_scale FROM community "
                "WHERE slug = %s",
                [slug],
            )
        from mlets.web.core.community import current_community

        return current_community()

    def _find_period(self, repo, community_id: str, options):
        from mlets.domain.models import Period

        if options["current_period"]:
            row = repo.conn.execute(
                "SELECT * FROM period WHERE community_id = %s AND status = 'open' "
                "AND opens_on <= %s AND closes_on >= %s "
                "ORDER BY opens_on DESC LIMIT 1",
                [community_id, date.today(), date.today()],
            ).fetchone()
            if row is None:
                raise CommandError("No open period covers today.")
        elif options["label"]:
            row = repo.conn.execute(
                "SELECT * FROM period WHERE community_id = %s AND label = %s",
                [community_id, options["label"]],
            ).fetchone()
            if row is None:
                raise CommandError(f"No period labelled {options['label']!r}.")
        else:
            raise CommandError("Give either --label or --current-period.")

        return Period(
            id=row["id"],
            community_id=row["community_id"],
            label=row["label"],
            opens_on=row["opens_on"],
            closes_on=row["closes_on"],
            status=row["status"],
            closed_at=row["closed_at"].isoformat() if row["closed_at"] else None,
            closed_by=row["closed_by"],
        )
