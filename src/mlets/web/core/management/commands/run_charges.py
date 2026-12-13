"""Apply the period-end charge.

    python manage.py run_charges --period "2026 Q1" --policy "Demurrage 1%"
    python manage.py run_charges --current-period --policy "Demurrage 1%"
    python manage.py run_charges --current-period --policy "Demurrage 1%" --dry-run

The point of this command is that the charge run does not need a web request
to happen. A community can schedule it — with cron, a systemd timer, or a
background worker — and the administrator does not have to be at a browser
when the month turns over.

The charge run itself is atomic: it posts every member's charge in one
transaction, so a failure part-way through charges nobody.
"""

from __future__ import annotations

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from mlets.domain.errors import LedgerError, NotFoundError, ValidationError
from mlets.infra.charge_run import ChargeRunService
from mlets.web.core.db import ledger_repo


class Command(BaseCommand):
    help = "Apply a charge policy to the members of a period."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--community",
            default=None,
            help="Slug of the community. Defaults to MLETS_COMMUNITY_SLUG.",
        )
        parser.add_argument("--period", default=None, help="Label of the period.")
        parser.add_argument(
            "--current-period",
            action="store_true",
            help="Use the period that covers today.",
        )
        parser.add_argument("--policy", required=True, help="Name of the charge policy.")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be charged without posting anything.",
        )
        parser.add_argument("--created-by", default="scheduled")

    def handle(self, *args, **options) -> None:
        from mlets.web.core.community import current_community

        if options["community"]:
            community = self._community_by_slug(options["community"])
        else:
            community = current_community()
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )

        try:
            with ledger_repo() as repo:
                period = self._find_period(repo, community["id"], options)
                policy = repo.get_charge_policy_by_name(
                    community["id"], options["policy"]
                )

                result = ChargeRunService(repo).run_charges(
                    community_id=str(community["id"]),
                    period_id=str(period.id),
                    policy_id=str(policy.id),
                    created_by=options["created_by"],
                    dry_run=options["dry_run"],
                )
        except (LedgerError, ValidationError, NotFoundError) as exc:
            raise CommandError(str(exc)) from exc

        verb = "Would charge" if options["dry_run"] else "Charged"
        self.stdout.write(
            f"{verb} {result.members_charged} member(s) for "
            f"{result.total_minor / 100:,.2f} in {period.label}."
        )
        if result.dust_numerator:
            self.stdout.write(
                f"Rounding remainder: {result.dust_numerator} of 10,000 minor units."
            )

    # -- helpers ------------------------------------------------------

    def _community_by_slug(self, slug: str):
        from mlets.web.core.db import query_one

        return query_one(
            "SELECT id, slug, name, unit_name, decimal_scale FROM community "
            "WHERE slug = %s",
            [slug],
        )

    def _find_period(self, repo, community_id: str, options):
        if options["current_period"]:
            row = repo.conn.execute(
                "SELECT * FROM period WHERE community_id = %s AND status = 'open' "
                "AND opens_on <= %s AND closes_on >= %s "
                "ORDER BY opens_on DESC LIMIT 1",
                [community_id, date.today(), date.today()],
            ).fetchone()
            if row is None:
                raise CommandError(
                    "No open period covers today. Open one with: "
                    "python manage.py open_period"
                )
        elif options["period"]:
            row = repo.conn.execute(
                "SELECT * FROM period WHERE community_id = %s AND label = %s",
                [community_id, options["period"]],
            ).fetchone()
            if row is None:
                raise CommandError(f"No period labelled {options['period']!r}.")
        else:
            raise CommandError("Give either --period or --current-period.")

        from mlets.domain.models import Period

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
