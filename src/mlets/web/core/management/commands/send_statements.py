"""Send the statement batch for a period.

    python manage.py send_statements --label "January 2026"
    python manage.py send_statements --latest

This is the retry path when a mailbox was unavailable at Close Period End. It
is the same function the button and the close use.
"""

from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand, CommandError

from mlets.web.communities.models import Period
from mlets.web.core.community import current_community
from mlets.web.core.db import query_one
from mlets.web.core.mail import send_period_statements


class Command(BaseCommand):
    help = "Email the Statement of Account for a period to every active member."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--community", default=None, help="Community slug.")
        parser.add_argument("--label", default=None, help="Period label.")
        parser.add_argument("--period-id", default=None, help="Period UUID.")
        parser.add_argument(
            "--latest",
            action="store_true",
            help="Use the most recently opened period.",
        )

    def handle(self, *args, **options) -> None:
        community = self._community(options["community"])
        if community is None:
            raise CommandError(
                "No community configured. Set MLETS_COMMUNITY_SLUG or pass --community."
            )
        period = self._period(community, options)
        summary = send_period_statements(
            community, period, actor="send_statements"
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Statements for {period.label}: {summary.sent} sent, "
                f"{summary.failed} failed, {summary.skipped} without an address."
            )
        )

    def _community(self, slug):
        if slug:
            return query_one("SELECT * FROM community WHERE slug = %s", [slug])
        return current_community()

    def _period(self, community, options) -> Period:
        periods = Period.objects.filter(community=community["id"]).order_by("-opens_on")
        if options["period_id"]:
            try:
                uuid.UUID(options["period_id"])
            except ValueError as exc:
                raise CommandError("--period-id must be a UUID.") from exc
            period = periods.filter(id=options["period_id"]).first()
        elif options["label"]:
            period = periods.filter(label=options["label"]).first()
        elif options["latest"]:
            period = periods.first()
        else:
            raise CommandError("Give --label, --period-id or --latest.")
        if period is None:
            raise CommandError("No matching period.")
        return period
