"""Create the community this deployment administers.

Creating a community also creates its Administration Account #1 — the
community's own account, where internal currency fees are credited.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from mlets.web.core.db import ledger_repo


class Command(BaseCommand):
    help = "Create a community (currency system) and its Administration Account #1."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--slug", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--unit", required=True, help="Name of one unit, e.g. 'Credits'")
        parser.add_argument(
            "--visibility",
            default="community",
            choices=["community", "members_only", "private"],
        )

    def handle(self, *args, **options) -> None:
        with ledger_repo() as repo:
            community = repo.create_community(
                slug=options["slug"],
                name=options["name"],
                unit_name=options["unit"],
                # Fixed: the internal currency is 1:1 with the national
                # currency, which uses 2 decimals.
                decimal_scale=2,
                balance_visibility=options["visibility"],
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Community {options['slug']} is ready ({community.id}).\n"
                f"  Administration Account #1: {community.administration_account_id}\n"
                f"Set MLETS_COMMUNITY_SLUG={options['slug']} in your environment."
            )
        )
