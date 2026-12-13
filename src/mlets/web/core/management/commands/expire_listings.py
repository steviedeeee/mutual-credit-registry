"""Mark active listings whose expiry date has passed as expired."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from mlets.web.core.db import query_one


class Command(BaseCommand):
    help = "Mark active listings past their expiry date as expired."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--community",
            default=None,
            help="Community slug. Defaults to every community.",
        )

    def handle(self, *args, **options) -> None:
        community_id = None
        if options["community"]:
            row = query_one(
                "SELECT id FROM community WHERE slug = %s",
                [options["community"]],
            )
            if row is None:
                raise CommandError(
                    f"No community with slug {options['community']!r}."
                )
            community_id = row["id"]

        sql = (
            "UPDATE listing SET status = 'expired', updated_at = now() "
            "WHERE status = 'active' AND expires_on IS NOT NULL "
            "AND expires_on < CURRENT_DATE"
        )
        params: list[object] = []
        if community_id is not None:
            sql += " AND community_id = %s"
            params.append(community_id)

        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            count = cursor.rowcount

        self.stdout.write(self.style.SUCCESS(f"Expired {count} listing(s)."))
