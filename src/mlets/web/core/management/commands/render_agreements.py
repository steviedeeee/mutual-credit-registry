"""Render the agreement and the side-letters as PDFs.

    python manage.py render_agreements --output docs/agreements

Writes one PDF for the agreement and one side-letter per member, ready to
print for signature. The wording comes from the same templates the web
views use, so a document printed here and one printed from the browser
cannot drift apart.
"""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection
from django.template.loader import render_to_string
from weasyprint import HTML

from mlets.web.core.agreements import amended_on


class Command(BaseCommand):
    help = "Render the Account Holder's Agreement and the member side-letters as PDFs."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--output",
            default="docs/agreements",
            help="Directory to write the PDFs into.",
        )
        parser.add_argument(
            "--slug",
            default=None,
            help="The community to render for. Defaults to MLETS_COMMUNITY_SLUG.",
        )
        parser.add_argument(
            "--members-only",
            action="store_true",
            help="Skip the agreement itself and write only the side-letters.",
        )

    def handle(self, *args, **options) -> None:
        from mlets.web.core.community import current_community

        community = current_community()
        if community is None:
            self.stderr.write(
                self.style.ERROR(
                    "No community configured. Set MLETS_COMMUNITY_SLUG, or pass --slug."
                )
            )
            return

        out = Path(options["output"])
        out.mkdir(parents=True, exist_ok=True)
        context = {"community": community, "amended_on": amended_on()}

        def write_pdf(template: str, ctx: dict, filename: str) -> None:
            html = render_to_string(template, ctx)
            document = HTML(string=html, base_url=str(settings.BASE_DIR))
            document.write_pdf(out / filename)

        if not options["members_only"]:
            write_pdf(
                "agreements/account_holders_agreement.html",
                context,
                "account-holders-agreement.pdf",
            )
            self.stdout.write(f"  wrote {out / 'account-holders-agreement.pdf'}")

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT ms.id, ms.member_number, m.first_name, m.last_name,
                       m.display_name, m.member_number AS person_number
                  FROM membership ms
                  JOIN member m ON m.id = ms.member_id
                 WHERE ms.community_id = %s
                 ORDER BY ms.member_number
                """,
                [community["id"]],
            )
            members = cursor.fetchall()

        for _member_id, member_number, first, last, display, person_number in members:
            name = " ".join(p for p in (first, last) if p).strip() or display or person_number
            member_context = {
                **context,
                "membership": {"member_number": member_number},
                "member": {"full_name": name, "member_number": person_number},
            }
            write_pdf(
                "agreements/currency_side_letter.html",
                member_context,
                f"side-letter-{member_number}.pdf",
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote {len(members)} side-letter(s) and the agreement into {out}."
            )
        )
