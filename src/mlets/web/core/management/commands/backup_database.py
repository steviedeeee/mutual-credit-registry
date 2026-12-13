"""Take a database backup without signing out.

    python manage.py backup_database
    python manage.py backup_database --actor "Joan"

A backup normally runs before a sign-out completes. This command is for the
operator who wants one at another time, for example before a restore drill or
before a large correction. It records the attempt in ``backup_log`` and keeps
the same last-30 rule as the sign-out backup.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from mlets.web.core.backup import create_backup


class Command(BaseCommand):
    help = "Take a recorded custom-format database backup."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--actor", default="backup_database")

    def handle(self, *args, **options) -> None:
        outcome = create_backup(actor=options["actor"])
        if not outcome.ok:
            raise CommandError(f"The backup failed: {outcome.error}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Backup written to {outcome.log.path} "
                f"({outcome.log.size_bytes or 0} bytes)."
            )
        )
