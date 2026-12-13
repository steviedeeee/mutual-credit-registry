"""Open a period.

    python manage.py open_period --label "2026 Q2" --opens 2026-04-01 --closes 2026-06-30

Opening a period snapshots every member's opening balance and turnover, so
the period's statement shows where each member started.

Together with `run_charges` and `close_period`, this is the whole period-end
cycle from the command line, which is what makes it schedulable.
"""

from __future__ import annotations

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from mlets.domain.errors import LedgerError, ValidationError
from mlets.infra.charge_run import ChargeRunService
from mlets.web.core.db import ledger_repo


class Command(BaseCommand):
    help = "Open a period and snapshot the opening balances."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument("--label", required=True, help="e.g. '2026 Q2'.")
        parser.add_argument("--opens", required=True, help="YYYY-MM-DD")
        parser.add_argument("--closes", required=True, help="YYYY-MM-DD")
        parser.add_argument("--created-by", default="scheduled")

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )

        try:
            with ledger_repo() as repo:
                period = ChargeRunService(repo).open_period(
                    community_id=str(community["id"]),
                    label=options["label"],
                    opens_on=date.fromisoformat(options["opens"]),
                    closes_on=date.fromisoformat(options["closes"]),
                    created_by=options["created_by"],
                )
        except (LedgerError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Period {period.label} is open, {period.opens_on} to {period.closes_on}."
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
