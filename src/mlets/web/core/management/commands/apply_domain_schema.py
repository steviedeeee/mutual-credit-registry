"""Apply the domain schema, and upgrade it to the newest version.

The domain tables are defined by ``db/schema.sql`` (version 1) and the numbered
files in ``db/migrations/``. Django's migrations only manage Django's own tables
(auth, admin, sessions).

    python manage.py migrate                # Django's tables
    python manage.py apply_domain_schema   # the domain's tables, upgraded
    python manage.py apply_domain_schema --drop   # destroys ledger data
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from mlets.infra.schema import apply_schema, current_version

DROP_SQL = """
DROP VIEW IF EXISTS community_balance_check CASCADE;
DROP VIEW IF EXISTS account_balance CASCADE;
DROP TABLE IF EXISTS
  idempotency_record, audit_event, announcement, listing,
  listing_category, period_balance, charge_run_item,
  charge_run, charge_policy, acknowledgement, payment_line,
  payment, period, membership, ledger_account, member,
  community, schema_version CASCADE;
DROP FUNCTION IF EXISTS assert_payment_balanced() CASCADE;
DROP FUNCTION IF EXISTS assert_line_community_matches() CASCADE;
DROP FUNCTION IF EXISTS assert_payment_wellformed() CASCADE;
"""


class Command(BaseCommand):
    help = "Create or upgrade the domain tables from db/schema.sql and db/migrations/."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--drop",
            action="store_true",
            help="Drop the domain tables first. Destroys ledger data.",
        )

    def handle(self, *args, **options) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            if options["drop"]:
                self.stdout.write("Dropping the existing domain tables...")
                cursor.execute(DROP_SQL)
            before = current_version(cursor)
            applied = apply_schema(cursor)

        if not applied:
            self.stdout.write(
                self.style.SUCCESS(f"Domain schema is up to date (version {before}).")
            )
            return
        self.stdout.write(
            self.style.SUCCESS(
                f"Domain schema applied: versions {', '.join(map(str, applied))}."
            )
        )
